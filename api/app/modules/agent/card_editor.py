"""Card editor — permite al operador modificar el dual_read_result desde el chat.

Flujo:
    1. Operador sube plano → dual_read emite card
    2. Sin confirmar, escribe en chat: "te faltó un zócalo trasero de 0.5 ml en tramo 2"
    3. `is_card_modification_message()` detecta por keywords
    4. `extract_card_patch()` llama a Claude para parsear el texto → ops JSON
    5. `apply_card_patch()` aplica las ops al dict del dual_read_result
    6. El caller re-emite la card actualizada + un mensaje textual con el resumen

PR #79.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import anthropic

from app.core.config import settings
from app.core.company_config import get as _cfg

from app.modules.usage.registro import registrar_uso

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────
# 1) Detección de mensaje de modificación (heurística por keywords)
# ─────────────────────────────────────────────────────────────────────

_ACTION_KEYWORDS = (
    "falt",       # falto, faltó, falta, falte
    "agreg",      # agregá, agrega, agregar
    "sumá", "sumar", "añad", "poné", "poner",
    "sac", "remov", "quit", "borr", "elimin",
    "modific", "cambi", "correg", "edit", "ajust", "rectific",
)

_NOUN_KEYWORDS = (
    "zócal", "zocal",
    "mesada", "tramo", "pieza", "sector",
    "bacha", "pileta",  # para agregar/quitar MO asociada (scope limitado)
)


def _mark_verified(field: dict) -> None:
    """El operador corrigió este valor: deja de estar "sin respaldo" (VERIFICAR)."""
    if isinstance(field, dict):
        field["status"] = "CONFIRMADO"
        field.pop("unanchored_reason", None)


def is_card_modification_message(msg: str) -> bool:
    """¿El mensaje parece pedir una modificación del card no confirmado?

    Heurística barata por keywords. Debe combinar una ACCIÓN + un SUSTANTIVO
    de pieza para calificar. Ej:
        "te falto un zocalo" → True (falt + zocal)
        "agregá una mesada nueva" → True
        "¿cuánto sale?" → False (ningún keyword)
    """
    if not msg or not msg.strip():
        return False
    m = msg.lower()
    has_action = any(kw in m for kw in _ACTION_KEYWORDS)
    has_noun = any(kw in m for kw in _NOUN_KEYWORDS)
    return has_action and has_noun


# ─────────────────────────────────────────────────────────────────────
# 2) Parseo NL → ops (via LLM chico)
# ─────────────────────────────────────────────────────────────────────

_EXTRACTOR_SYSTEM = """Sos un extractor de operaciones de edición para un card de presupuesto
de marmolería. El operador describe en texto libre un cambio al despiece
detectado automáticamente. Devolvé JSON con las operaciones a aplicar.

Operaciones válidas:
- add_zocalo: {"op": "add_zocalo", "sector_id": "X", "tramo_id": "Y",
              "lado": "trasero|lateral_izq|lateral_der|frontal|<custom>",
              "ml": <number>, "alto_m": <number, OPCIONAL>}
- remove_zocalo: {"op": "remove_zocalo", "sector_id": "X", "tramo_id": "Y",
                  "lado": "<lado>"}
- edit_zocalo_ml: {"op": "edit_zocalo_ml", "sector_id": "X", "tramo_id": "Y",
                   "lado": "<lado>", "ml": <number>}
- edit_zocalo_alto: {"op": "edit_zocalo_alto", "sector_id": "X",
                     "tramo_id": "Y", "lado": "<lado>", "alto_m": <number>}
- add_tramo: {"op": "add_tramo", "sector_id": "X",
              "descripcion": "...", "largo_m": <number>, "ancho_m": <number>}
- remove_tramo: {"op": "remove_tramo", "sector_id": "X", "tramo_id": "Y"}
- edit_tramo: {"op": "edit_tramo", "sector_id": "X", "tramo_id": "Y",
               "field": "largo_m|ancho_m|m2", "value": <number>}

Reglas:
- Usá `sector_id` y `tramo_id` tal como aparecen en el dual_read actual
  (te lo paso adjunto).
- Si el operador no especifica sector pero hay uno solo → usá ese.
- Si el operador dice "tramo 2" o "segundo tramo" → mapeá al tramo_id
  por posición (primer tramo = tramos[0], segundo = tramos[1], etc.).
- Si el operador dice medidas en cm, convertilas a m (50 cm → 0.50).
- ALTO DEL ZÓCALO: si el operador NO especifica el alto, OMITÍ el campo
  `alto_m` por completo. El sistema aplica el default configurable de la
  marmolería. NUNCA inventes ni asumas un alto cuando el operador no lo dijo.
- Si no hay suficiente info para una op concreta, devolvé operación
  `ask_operator` con el campo faltante:
  {"op": "ask_operator", "reason": "..."}

Devolvé SOLO JSON. Si son múltiples ops, array. Sin texto extra.
Ejemplo de output (zócalo sin alto especificado → SIN `alto_m`):
```json
[{"op": "add_zocalo", "sector_id": "cocina", "tramo_id": "tramo_2",
  "lado": "trasero", "ml": 0.5}]
```
"""


async def extract_card_patch(msg: str, current_dr: dict) -> list[dict]:
    """Llama a Claude para extraer las operaciones de edición del texto libre.

    Si Claude devuelve `ask_operator`, el caller debe formular la pregunta.
    Si JSON parse falla o respuesta vacía → devuelve lista vacía (caller
    hace fallback a pregunta genérica).
    """
    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    # Context para el extractor: solo la estructura relevante del card.
    compact_state = {
        "sectores": [
            {
                "id": s.get("id", ""),
                "tipo": s.get("tipo", ""),
                "tramos": [
                    {
                        "id": t.get("id", ""),
                        "descripcion": t.get("descripcion", ""),
                        "largo_m": _num(t.get("largo_m")),
                        "ancho_m": _num(t.get("ancho_m")),
                        "zocalos": [
                            {"lado": z.get("lado", ""), "ml": z.get("ml", 0),
                             "alto_m": z.get("alto_m", 0)}
                            for z in t.get("zocalos", [])
                        ],
                    }
                    for t in s.get("tramos", [])
                ],
            }
            for s in current_dr.get("sectores", [])
        ],
    }
    user_text = (
        f"CARD ACTUAL:\n```json\n{json.dumps(compact_state, ensure_ascii=False, indent=2)}\n```\n\n"
        f"TEXTO DEL OPERADOR:\n```\n{msg}\n```\n\n"
        "Extraé las operaciones como array JSON."
    )
    try:
        response = await client.messages.create(
            model=settings.ANTHROPIC_MODEL,
            max_tokens=1500,
            system=_EXTRACTOR_SYSTEM,
            messages=[{"role": "user", "content": user_text}],
        )
    except Exception as e:
        logger.warning(f"[card-editor] LLM extract failed: {e}")
        return []
    await registrar_uso(None, settings.ANTHROPIC_MODEL, getattr(response, "usage", None), "edicion")

    text = ""
    for block in response.content:
        if hasattr(block, "text"):
            text += block.text
    text = text.strip()
    # Strip markdown fences si las hay
    import re
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        ops = json.loads(text)
    except json.JSONDecodeError as e:
        logger.warning(f"[card-editor] JSON parse failed: {e}; raw={text[:200]}")
        return []
    if isinstance(ops, dict):
        ops = [ops]
    if not isinstance(ops, list):
        return []
    return ops


def _num(field: Any) -> float:
    """Extrae el valor numérico de un FieldValue (dict con 'valor') o número crudo."""
    if isinstance(field, dict):
        return float(field.get("valor", 0) or 0)
    try:
        return float(field or 0)
    except (TypeError, ValueError):
        return 0.0


# ─────────────────────────────────────────────────────────────────────
# 3) Aplicar patch al dict del dual_read_result
# ─────────────────────────────────────────────────────────────────────


def _find_sector(dr: dict, sector_id: str) -> dict | None:
    for s in dr.get("sectores", []):
        if s.get("id") == sector_id:
            return s
    # Fallback: single sector → devolver ese
    if len(dr.get("sectores", [])) == 1:
        return dr["sectores"][0]
    return None


def _find_tramo(sector: dict, tramo_id: str) -> dict | None:
    for t in sector.get("tramos", []):
        if t.get("id") == tramo_id:
            return t
    return None


def _find_zocalo(tramo: dict, lado: str) -> tuple[int, dict] | tuple[None, None]:
    for i, z in enumerate(tramo.get("zocalos", [])):
        if z.get("lado") == lado:
            return i, z
    return None, None


def apply_card_patch(dr: dict, ops: list[dict]) -> tuple[dict, list[str], list[str]]:
    """Aplica las operaciones al dict del dual_read_result.

    Retorna (dr_modificado, mensajes_aplicados, mensajes_de_error).
    Las operaciones inválidas se ignoran y se reportan en errores.
    """
    applied: list[str] = []
    errors: list[str] = []
    for op in ops:
        try:
            kind = op.get("op")
            if kind == "add_zocalo":
                s = _find_sector(dr, op.get("sector_id", ""))
                if not s:
                    errors.append(f"sector '{op.get('sector_id')}' no encontrado")
                    continue
                t = _find_tramo(s, op.get("tramo_id", ""))
                if not t:
                    errors.append(f"tramo '{op.get('tramo_id')}' no encontrado")
                    continue
                t.setdefault("zocalos", []).append({
                    "lado": op.get("lado", "trasero"),
                    "ml": float(op.get("ml", 0) or 0),
                    # sprint-4/zocalo-card-editor-fix (cierre saga · fast-follow
                    # audit #502): default del alto desde config editable, no
                    # hardcodeado. `or` preserva el comportamiento previo (0 o
                    # ausente → default · un zócalo de 0cm no es válido).
                    "alto_m": float(op.get("alto_m") or _cfg("measurements.default_zocalo_height", 0.05)),
                    "status": "CONFIRMADO",
                    "opus_ml": None,
                    "sonnet_ml": None,
                    "_manual": True,
                })
                applied.append(
                    f"agregué zócalo {op.get('lado')} {op.get('ml')}ml × {op.get('alto_m')}m en {t.get('id')}"
                )
            elif kind == "remove_zocalo":
                s = _find_sector(dr, op.get("sector_id", ""))
                if not s:
                    errors.append(f"sector '{op.get('sector_id')}' no encontrado")
                    continue
                t = _find_tramo(s, op.get("tramo_id", ""))
                if not t:
                    errors.append(f"tramo '{op.get('tramo_id')}' no encontrado")
                    continue
                idx, _ = _find_zocalo(t, op.get("lado", ""))
                if idx is None:
                    errors.append(f"zócalo {op.get('lado')} no existe en {t.get('id')}")
                    continue
                t["zocalos"].pop(idx)
                applied.append(f"removí zócalo {op.get('lado')} de {t.get('id')}")
            elif kind == "edit_zocalo_ml":
                s = _find_sector(dr, op.get("sector_id", ""))
                t = _find_tramo(s, op.get("tramo_id", "")) if s else None
                idx, z = _find_zocalo(t, op.get("lado", "")) if t else (None, None)
                if z is None:
                    errors.append(f"zócalo {op.get('lado')} no encontrado para editar ml")
                    continue
                z["ml"] = float(op.get("ml", 0) or 0)
                _mark_verified(z)
                applied.append(f"edité zócalo {op.get('lado')} de {t.get('id')}: ml={z['ml']}")
            elif kind == "edit_zocalo_alto":
                s = _find_sector(dr, op.get("sector_id", ""))
                t = _find_tramo(s, op.get("tramo_id", "")) if s else None
                idx, z = _find_zocalo(t, op.get("lado", "")) if t else (None, None)
                if z is None:
                    errors.append(f"zócalo {op.get('lado')} no encontrado para editar alto")
                    continue
                z["alto_m"] = float(op.get("alto_m", 0) or 0)
                applied.append(
                    f"edité zócalo {op.get('lado')} de {t.get('id')}: alto={z['alto_m']}m"
                )
            elif kind == "add_tramo":
                s = _find_sector(dr, op.get("sector_id", ""))
                if not s:
                    errors.append(f"sector '{op.get('sector_id')}' no encontrado")
                    continue
                new_id = f"manual_{len(s.get('tramos', [])) + 1}"
                largo = float(op.get("largo_m", 0) or 0)
                ancho = float(op.get("ancho_m", 0.60) or 0.60)
                s.setdefault("tramos", []).append({
                    "id": new_id,
                    "descripcion": op.get("descripcion", f"Tramo adicional {new_id}"),
                    "largo_m": {"valor": largo, "status": "CONFIRMADO", "opus": None, "sonnet": None},
                    "ancho_m": {"valor": ancho, "status": "CONFIRMADO", "opus": None, "sonnet": None},
                    "m2": {"valor": round(largo * ancho, 2), "status": "CONFIRMADO", "opus": None, "sonnet": None},
                    "zocalos": [],
                    "frentin": [],
                    "regrueso": [],
                    "_manual": True,
                })
                applied.append(
                    f"agregué tramo '{op.get('descripcion', new_id)}' "
                    f"{largo}×{ancho} en sector {s.get('id')}"
                )
            elif kind == "remove_tramo":
                s = _find_sector(dr, op.get("sector_id", ""))
                if not s:
                    errors.append(f"sector '{op.get('sector_id')}' no encontrado")
                    continue
                tid = op.get("tramo_id", "")
                before = len(s.get("tramos", []))
                s["tramos"] = [t for t in s.get("tramos", []) if t.get("id") != tid]
                if len(s["tramos"]) == before:
                    errors.append(f"tramo '{tid}' no encontrado")
                    continue
                applied.append(f"removí tramo {tid} de sector {s.get('id')}")
            elif kind == "edit_tramo":
                s = _find_sector(dr, op.get("sector_id", ""))
                t = _find_tramo(s, op.get("tramo_id", "")) if s else None
                if t is None:
                    errors.append(f"tramo '{op.get('tramo_id')}' no encontrado")
                    continue
                field = op.get("field", "")
                value = float(op.get("value", 0) or 0)
                if field not in ("largo_m", "ancho_m", "m2"):
                    errors.append(f"field inválido: {field}")
                    continue
                t[field]["valor"] = value
                _mark_verified(t[field])
                if field in ("largo_m", "ancho_m"):
                    t["_manual"] = True  # lo verificó el operador: origen EDITADO, sin VERIFICAR
                # Si cambió largo o ancho, recomputar m2 automático.
                if field in ("largo_m", "ancho_m") and "m2" in t:
                    lm = _num(t.get("largo_m"))
                    am = _num(t.get("ancho_m"))
                    t["m2"]["valor"] = round(lm * am, 2)
                applied.append(f"edité {t.get('id')}: {field}={value}")
            elif kind == "ask_operator":
                # El extractor pidió más info — no aplicamos, el caller lo usa
                # para formular la pregunta.
                errors.append(f"ask_operator: {op.get('reason', 'info faltante')}")
            else:
                errors.append(f"op desconocida: {kind}")
        except Exception as e:
            errors.append(f"error aplicando {op.get('op', '?')}: {e}")
    return dr, applied, errors


def format_patch_summary(applied: list[str], errors: list[str]) -> str:
    """Genera el mensaje textual que Valentina le devuelve al operador."""
    lines: list[str] = []
    if applied:
        lines.append("✅ Card actualizado:")
        for a in applied:
            lines.append(f"  • {a}")
    if errors:
        lines.append("⚠️ No pude aplicar:")
        for e in errors:
            lines.append(f"  • {e}")
        lines.append(
            "\nSi querés, aclaramelo con más detalle (ej: qué tramo, qué lado, "
            "largo y alto exactos)."
        )
    if not applied and not errors:
        lines.append(
            "No pude interpretar el cambio. ¿Podés detallar qué pieza "
            "(zócalo/mesada/sector) y qué medidas?"
        )
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────
# PR #378 — Lock post-confirmación y reopen explícito
#
# Helper reutilizable para resetear un quote de Paso 2 → Paso 1.
# Consumidores:
#   1. El revert automático del card_editor cuando detecta una
#      modificación desde el chat post-confirmación.
#   2. El endpoint POST /api/quotes/:id/reopen-measurements que usa el
#      frontend cuando el operador aprieta "Editar despiece".
#
# Antes este bloque de limpieza estaba inline en agent.py (líneas
# ~1715-1728). Lo centralizamos acá para una sola fuente de verdad —
# si mañana se agrega un nuevo campo derivado de Paso 2 (ej:
# verified_derived_pieces en PR #377, verified_commercial_attrs en
# #374), este helper lo cubre y no hay que cambiar 2 lugares.
# ─────────────────────────────────────────────────────────────────────


# Lista canónica de keys de `quote_breakdown` que representan estado
# derivado de Paso 2 (material + MO + totales + contexto confirmado).
# Al resetear a Paso 1 se quitan todas. `dual_read_result` NO está acá
# — ese es el despiece, se preserva (eventualmente con patch aplicado
# por el caller antes del reset).
_PASO2_DERIVED_KEYS = (
    "calc_edits",  # correcciones a mano del paso 4: se pierden al rehacer el cálculo
    # Confirmación de medidas
    "verified_context",
    "verified_measurements",
    "measurements_confirmed",  # campo legacy — se limpia por defensa
    "verified_commercial_attrs",  # PR #374
    "verified_derived_pieces",  # PR #377
    # Material + pricing
    "material_name",
    "material_m2",
    "material_price_unit",
    "material_currency",
    "discount_amount",
    "discount_pct",
    # Totales
    "total_ars",
    "total_usd",
    "total_mo_ars",
    # MO + sectores + piezas detalladas
    "mo_items",
    "sectors",
    "sinks",
    "piece_details",
    "mo_discount_amount",
    "mo_discount_pct",
    # Merma / sobrante
    "sobrante_m2",
    "sobrante_total",
    # Paso 1 snapshots
    "paso1_pieces",
    "paso1_total_m2",
)


def is_paso2_confirmed(quote_breakdown: dict | None) -> bool:
    """True si el quote ya pasó por la confirmación de medidas
    (`verified_context` existe).

    Usado tanto por el endpoint reopen como por el frontend
    (indirectamente via el breakdown que trae GET /quotes/:id) para
    decidir si mostrar los inputs lockeados + el botón "Editar despiece".
    """
    if not quote_breakdown:
        return False
    return bool(
        quote_breakdown.get("verified_context")
        or quote_breakdown.get("measurements_confirmed")
    )


# ─────────────────────────────────────────────────────────────────────
# PR #380 — Rehydrate de historial de chat (para quotes legacy)
#
# PR #379 arregló la persistencia hacia adelante: los quotes nuevos
# guardan en `Quote.messages` el JSON real de las cards en lugar de
# placeholders `_SHOWN_`, no arrastran el bloque "[TEXTO EXTRAÍDO DEL
# PDF]" al content del user turn, y no persisten el fake user
# "(contexto confirmado)".
#
# Este helper ataca lo opuesto: quotes VIEJOS que ya quedaron con
# historial contaminado en DB. Aplica el mismo criterio de "reconstruir
# estado real" sobre los messages persistidos, usando el `quote_breakdown`
# como fuente de verdad para rehidratar las cards cuando sea posible.
#
# Reglas de diseño (condiciones del operador):
# - **Idempotente**: correrlo N veces devuelve siempre el mismo shape.
#   Si no hay nada que reconstruir, devuelve (messages_in, False).
# - **No inventar**: si falta la data fuente (ej: no hay
#   `dual_read_result` cacheado), se descarta el marker en lugar de
#   rellenar con un placeholder falso.
# - **No tocar cálculo**: el `quote_breakdown` se LEE pero no se
#   modifica. Totales, MO, material — intactos.
# - **Preservar mensajes legítimos**: brief del operador (truncado si
#   estaba contaminado), Paso 2 markdown, turns user reales, cards
#   ya en formato correcto — todos intactos.
# - **No empeorar quotes sanos**: si el historial ya no tiene markers
#   legacy, el helper devuelve changed=False y el caller skipea el
#   UPDATE.
# ─────────────────────────────────────────────────────────────────────


# Patrones prohibidos que el helper detecta en el content de un user
# turn para limpieza (el bloque va solo a Claude, no al historial).
_CONTAMINATION_PREFIXES = (
    "[TEXTO EXTRAÍDO DEL PDF",
    "[SISTEMA",
)


def _content_to_text(content) -> str:
    """Flatten content (string o lista de blocks) a un solo string.

    El shape de `Quote.messages[i].content` puede ser:
    - string (turns simples, el path común post-#379)
    - list[{"type": "text", "text": "..."}] (bloques, pre-#379 casi
      siempre para user turns con plan_image + text).

    Para las comparaciones de patrón necesitamos un string canónico.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text") or "")
        return "".join(parts)
    return ""


def _strip_contamination(text: str) -> str:
    """Corta el text al primer marker de contaminación interna.

    Un user turn pre-#379 podía ser "cotizar cocina X [TEXTO EXTRAÍDO
    DEL PDF — DATOS EXACTOS]... dump completo...". Queremos conservar
    la parte real ("cotizar cocina X") y descartar el resto.
    """
    first_marker = -1
    for marker in _CONTAMINATION_PREFIXES:
        idx = text.find(marker)
        if idx != -1 and (first_marker == -1 or idx < first_marker):
            first_marker = idx
    if first_marker == -1:
        return text
    return text[:first_marker]


def rehydrate_messages(
    messages: list[dict] | None,
    quote_breakdown: dict | None,
) -> tuple[list[dict], bool]:
    """Reconstruye el historial de chat para un quote legacy.

    Detección + transformación en un solo pase:

    1. Marker `__DUAL_READ_CARD_SHOWN__` (assistant) →
       - Si `breakdown.dual_read_result` existe: reemplazar por
         `__DUAL_READ__{json}` con el JSON real. Frontend lo renderiza
         como card.
       - Si no: descartar el turn (no reconstruible, no inventamos).

    2. Marker `__CONTEXT_ANALYSIS_SHOWN__` (assistant) →
       - Si `breakdown.context_analysis_pending` existe (pre-confirm):
         reemplazar por `__CONTEXT_ANALYSIS__{json}`.
       - Si no (post-confirm poppea ese campo): descartar. La
         información sigue viva en `verified_context_analysis` y se
         usa downstream; la card visual se pierde — aceptado.

    3. User turn "(contexto confirmado)" → descartar. Era un fake
       separador visual. El `[CONTEXT_CONFIRMED]<json>` real que
       confirma el contexto ya existe como turn previo y el frontend
       lo renderiza como pill.

    4. User turn con `[TEXTO EXTRAÍDO DEL PDF` o `[SISTEMA` en el
       content → truncar al primer marker. Si queda algo después del
       trim, mantener ese text como el content real del turn. Si queda
       vacío, reemplazar por "(adjunto plano)".

    5. Cualquier otro turn → preservar tal cual.

    Returns:
        (new_messages, changed) — changed=True si el helper hizo algún
        cambio, False si el historial ya estaba limpio (idempotencia).
    """
    if not messages:
        return (list(messages or []), False)

    quote_breakdown = quote_breakdown or {}
    # PR #382 — Fuente de verdad para la card del despiece:
    # - `verified_measurements` (post-confirm del operador, incluye edits
    #   y candidatas aplicadas — las 3 medidas confirmadas de Bernardi).
    # - `dual_read_result` (pre-confirm — puede tener tramos vacíos que el
    #   dual_read no pudo resolver y el operador iba a llenar).
    # Prioridad: verified > dual_read. Si el quote pasó por confirmación
    # de medidas, la card debe reflejar el estado final, no el snapshot
    # original.
    dual_read_source = (
        quote_breakdown.get("verified_measurements")
        or quote_breakdown.get("dual_read_result")
    )
    context_pending = quote_breakdown.get("context_analysis_pending")

    new_messages: list[dict] = []
    changed = False

    def _dual_read_block() -> str:
        """Serializa la card de despiece con la fuente autoritativa."""
        return "__DUAL_READ__" + json.dumps(dual_read_source, ensure_ascii=False)

    for msg in messages:
        role = msg.get("role")
        content = msg.get("content")
        text = _content_to_text(content).strip()

        # Rule 3 — fake user turn "(contexto confirmado)"
        if role == "user" and text == "(contexto confirmado)":
            changed = True
            continue

        # Rule 1 — __DUAL_READ_CARD_SHOWN__ (marker vacío)
        if role == "assistant" and text == "__DUAL_READ_CARD_SHOWN__":
            changed = True
            if dual_read_source:
                new_messages.append({**msg, "content": _dual_read_block()})
            # Else: descartar (no reconstruible)
            continue

        # Rule 1b (PR #382) — __DUAL_READ__<json> stale
        # Escenario: el helper viejo ya rehidrató un quote usando
        # `dual_read_result` (pre-confirm) en lugar de
        # `verified_measurements`. El content quedó como
        # `__DUAL_READ__<dual_read_result>` con tramos vacíos. Detectamos
        # el mismatch y regeneramos con la fuente correcta.
        #
        # Idempotencia: si el JSON embebido ya coincide con
        # `dual_read_source`, no se marca changed.
        if role == "assistant" and text.startswith("__DUAL_READ__") and dual_read_source:
            try:
                existing = json.loads(text.replace("__DUAL_READ__", "", 1))
            except (json.JSONDecodeError, ValueError):
                existing = None
            if existing != dual_read_source:
                changed = True
                new_messages.append({**msg, "content": _dual_read_block()})
                continue
            # Ya coincide — preservar sin tocar.
            new_messages.append(msg)
            continue

        # Rule 2 — __CONTEXT_ANALYSIS_SHOWN__
        if role == "assistant" and text == "__CONTEXT_ANALYSIS_SHOWN__":
            changed = True
            if context_pending:
                new_content = (
                    "__CONTEXT_ANALYSIS__"
                    + json.dumps(context_pending, ensure_ascii=False)
                )
                new_messages.append({**msg, "content": new_content})
            # Else: descartar (no reconstruible post-confirmación)
            continue

        # Rule 4 — user turn contaminado con bloques internos
        if role == "user" and any(
            prefix in text for prefix in _CONTAMINATION_PREFIXES
        ):
            cleaned = _strip_contamination(text).strip()
            changed = True
            if not cleaned:
                cleaned = "(adjunto plano)"
            # Normalizamos content como string puro post-#379.
            new_messages.append({**msg, "content": cleaned})
            continue

        # Preservar el turn legítimo.
        new_messages.append(msg)

    return (new_messages, changed)


# ─────────────────────────────────────────────────────────────────────
# PR #383 — Reset del historial al reabrir edición
#
# Cuando el operador aprieta "Editar despiece" o "Editar contexto"
# (endpoints /reopen-measurements y /reopen-context), se corta el chat
# desde la card respectiva y se regenera con los datos actuales del
# breakdown. Objetivo: evitar que el historial viejo (Paso 2 stale,
# preguntas de Valentina pidiendo datos que ya están, etc.) quede
# mezclado con el estado nuevo post-edición.
#
# Regla explícita del operador: "Nunca dejar historial viejo mezclado
# con estado nuevo. Nunca borrar el brief inicial del operador." — por
# eso el corte es desde la card hacia adelante, preservando todo lo
# previo (brief, attachments, turns comerciales pre-card).
# ─────────────────────────────────────────────────────────────────────


def truncate_history_at_card(
    messages: list[dict] | None,
    *,
    marker_prefix: str,
    new_payload: dict | None,
) -> tuple[list[dict], bool]:
    """Corta el historial desde el ÚLTIMO turn `assistant` cuyo content
    empieza con `marker_prefix` (inclusive) y opcionalmente regenera ese
    turn con `new_payload`.

    Args:
        messages: turns tal como están en `Quote.messages`. Puede ser None.
        marker_prefix: `"__DUAL_READ__"` o `"__CONTEXT_ANALYSIS__"`.
        new_payload: si no es None, se serializa a JSON y se appendea
            como nuevo turn assistant con el mismo `marker_prefix`.
            Si es None, la card NO se regenera — el historial queda sin
            ella (caso raro: reabrir cuando no hay data para reconstruir).

    Returns:
        `(new_messages, changed)`. `changed=False` si no se encontró el
        marker en el historial (no hay nada que cortar — el helper no
        agrega una card from scratch).

    Idempotente pragmáticamente: llamar 2 veces con el mismo payload
    produce el mismo resultado (se corta después del assistant con
    marker, se vuelve a regenerar con el mismo payload).
    """
    if not messages:
        return ([], False)

    last_idx = -1
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg.get("role") != "assistant":
            continue
        content_text = _content_to_text(msg.get("content"))
        if content_text.startswith(marker_prefix):
            last_idx = i
            break

    if last_idx == -1:
        # No encontramos la card. No inventamos — devolvemos el
        # historial sin tocar. El endpoint caller decide qué hacer
        # (típicamente: reset del breakdown igual, pero chat intacto).
        return (list(messages), False)

    new_messages = list(messages[:last_idx])
    if new_payload is not None:
        new_messages.append({
            "role": "assistant",
            "content": marker_prefix + json.dumps(new_payload, ensure_ascii=False),
        })
    return (new_messages, True)


def reset_quote_to_paso1(
    quote_breakdown: dict | None,
    *,
    preserve_dual_read_result: bool = True,
) -> dict:
    """Devuelve un breakdown nuevo con todos los campos de Paso 2 limpios
    — lleva al quote al estado "Paso 1 en edición".

    No muta el input. No accede a DB (mantener el helper puro).

    Args:
        quote_breakdown: el dict actual (puede ser None o {}).
        preserve_dual_read_result: si True (default), el despiece en
            `dual_read_result` se preserva — el operador lo edita desde
            ahí. Si el caller quiere reemplazarlo (ej: patch aplicado
            antes del reset), lo sobrescribe en el breakdown que
            devuelva este helper.

    Returns:
        Nuevo dict con las keys de Paso 2 removidas. El resto del
        breakdown (brief_analysis, dual_read_plan_hash, context_analysis_pending,
        verified_context_analysis, y cualquier metadata) se preserva.
    """
    if not quote_breakdown:
        return {}
    new_bd = dict(quote_breakdown)
    for key in _PASO2_DERIVED_KEYS:
        new_bd.pop(key, None)
    if not preserve_dual_read_result:
        new_bd.pop("dual_read_result", None)
    return new_bd


def reset_quote_to_pre_context(quote_breakdown: dict | None) -> dict:
    """Reset al estado "pre-confirmación de contexto" — tira todo lo de
    Paso 2 + `verified_context_analysis` pero preserva
    `context_analysis_pending` (para regenerar la card de contexto) y
    `dual_read_result`.

    Usado por el endpoint `/reopen-context`: el operador quiere modificar
    un dato del análisis de contexto (ej: material, cantidad de anafes,
    dirección). Volvemos a un estado donde la card `__CONTEXT_ANALYSIS__`
    es re-renderizable y el chat posterior (dual_read + Paso 2) queda
    invalidado.
    """
    if not quote_breakdown:
        return {}
    new_bd = reset_quote_to_paso1(quote_breakdown)
    new_bd.pop("verified_context_analysis", None)
    return new_bd
