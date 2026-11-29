"""Despiece de un plano SIN texto a partir de las cotas ya transcriptas.

La IA solo ARMA las piezas con números que ya están escritos en el plano: cada
largo/ancho es una cota o la suma de 2-3 cotas seguidas (ej. 0,59 + 0,60 en una L).
El código valida que cada sumando exista entre las cotas transcriptas, calcula la
suma y marca VERIFICAR toda medida que sea suma. Después se contrasta con los m²
impresos. Las funciones puras no usan DB ni LLM.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 45.0
EPS = 0.006
MAX_FALLBACK_DIFF_PCT = 25.0

_PROMPT = """Armá el despiece de este plano de marmolería. NO midas ni calcules sobre el dibujo: usá SOLO las cotas ya transcriptas que te paso.

Cotas transcriptas (metros): {cotas}
Superficies impresas en el plano (m²): {areas}

Devolvé SOLO JSON:
{{"mesadas": [{{"nombre": "Mesada 1", "con_pileta": true,
  "tramos": [{{"largo": [1.36], "ancho": [0.60]}}, {{"largo": [0.59, 0.60], "ancho": [0.60]}}]}}]}}

Reglas:
- Cada mesada es una pieza dibujada. Si tiene forma de L o U, partila en tramos rectangulares (uno por pata) y que NO se superpongan.
- "largo" y "ancho" son listas de cotas de la lista de arriba. Un solo número si la medida está escrita tal cual. Si el lado está acotado en dos o tres cotas seguidas (ej. 0,59 y 0,60 una detrás de la otra), poné esas cotas y yo las sumo.
- NUNCA pongas un número que no esté en la lista de cotas. Si no podés determinar una medida, dejá la lista vacía [].
- Usá las superficies impresas para chequear tu armado: largo × ancho de los tramos de una mesada debería dar su superficie.
- La pileta, el anafe y las medidas de artefactos no son tramos."""


def _match(value: float, cotas: list[float]) -> float | None:
    for c in cotas:
        if abs(c - value) <= EPS:
            return c
    return None


def _field(parts, cotas: list[float]) -> tuple[dict, bool]:
    """Lista de cotas → FieldValue. Devuelve (campo, es_suma)."""
    nums = []
    for p in parts if isinstance(parts, list) else []:
        try:
            v = float(str(p).replace(",", "."))
        except ValueError:
            return _empty("Una medida no es un número"), False
        m = _match(v, cotas)
        if m is None:
            return _empty(f"{v} no figura entre las cotas leídas"), False
        nums.append(m)
    if not nums or len(nums) > 3:
        return _empty("No se pudo determinar la medida"), False
    total = round(sum(nums), 3)
    if len(nums) == 1:
        return {"opus": None, "sonnet": None, "valor": total, "status": "CONFIRMADO"}, False
    suma = " + ".join(f"{n:.2f}" for n in nums)
    return {
        "opus": None, "sonnet": None, "valor": total, "status": "UNANCHORED",
        "unanchored_reason": f"Suma de cotas del plano ({suma} = {total:.2f}): verificá que sean seguidas",
    }, True


def _empty(reason: str) -> dict:
    return {"opus": None, "sonnet": None, "valor": None, "status": "DUDOSO", "reason": reason}


def build_dual_result(data: dict, cotas: list[float]) -> dict | None:
    """JSON del modelo → dual_read_result con el schema del lector multi-crop,
    o None si no armó ninguna pieza."""
    tramos = []
    notas = []
    for i, mesada in enumerate((data or {}).get("mesadas") or [], start=1):
        if not isinstance(mesada, dict):
            continue
        nombre = str(mesada.get("nombre") or f"Mesada {i}")[:40]
        pileta = bool(mesada.get("con_pileta"))
        for j, t in enumerate(mesada.get("tramos") or [], start=1):
            if not isinstance(t, dict):
                continue
            largo, suma_l = _field(t.get("largo"), cotas)
            ancho, suma_a = _field(t.get("ancho"), cotas)
            n_tramos = len(mesada.get("tramos") or [])
            desc = nombre + (f" — tramo {j}" if n_tramos > 1 else "")
            if pileta and j == 1:
                desc += " (con pileta)"
            tramo = {
                "id": f"t{len(tramos) + 1}",
                "descripcion": desc,
                "largo_m": largo, "ancho_m": ancho,
                "m2": {"opus": None, "sonnet": None,
                       "valor": round(largo["valor"] * ancho["valor"], 3)
                       if largo["valor"] and ancho["valor"] else None,
                       "status": "CONFIRMADO"},
                "zocalos": [], "frentin": [], "regrueso": [],
                "features": {"touches_wall": True, "sink_simple": pileta and j == 1},
                "suggested_candidates": [],
            }
            if suma_l or suma_a:
                notas.append(f"{desc}: medida armada sumando cotas del plano")
            tramos.append(tramo)
    if not tramos:
        return None
    return {
        "sectores": [{
            "id": "sector_cocina", "tipo": "cocina", "tramos": tramos,
            "ambiguedades": [{"tipo": "REVISION", "texto": n} for n in notas],
        }],
        "requires_human_review": True,
        "conflict_fields": [],
        "source": "SCANNED_PIECES",
        "view_type": "planta",
        "view_type_reason": "piezas armadas desde cotas transcriptas",
        "m2_warning": None,
    }


async def propose_pieces(image_bytes: bytes, cotas: list[float], areas: list[float],
                         brief_text: str = "", model: str | None = None,
                         debug: dict | None = None) -> dict | None:
    """Pide el armado de piezas y lo valida. None ante cualquier falla.
    `debug` (opcional) recibe lo que respondió el modelo o el error, para diagnóstico."""
    try:
        import anthropic
        from app.core.config import settings

        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        prompt = _PROMPT.format(
            cotas=", ".join(f"{c:.2f}" for c in cotas),
            areas=", ".join(f"{a:.2f}" for a in areas) or "(ninguna)",
        )
        if brief_text and brief_text.strip():
            prompt += f"\n\nTexto del operador junto al plano:\n{brief_text.strip()[:800]}"
        response = await asyncio.wait_for(
            client.messages.create(
                model=model or settings.ANTHROPIC_MODEL,
                max_tokens=1500,
                temperature=0,
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": "image/jpeg",
                        "data": base64.b64encode(image_bytes).decode(),
                    }},
                    {"type": "text", "text": prompt},
                ]}],
            ),
            timeout=TIMEOUT_SECONDS,
        )
        text = "".join(getattr(b, "text", "") for b in response.content).strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        data = json.loads(text)
        if debug is not None:
            debug["respuesta"] = data
        return build_dual_result(data, cotas)
    except Exception as e:  # noqa: BLE001 — no fatal: se usa el lector de siempre
        logger.warning(f"[scanned-pieces] falló ({type(e).__name__}): {e}")
        if debug is not None:
            debug["error"] = f"{type(e).__name__}: {e}"[:300]
        return None


def acceptable(result: dict | None, areas: list[float]) -> bool:
    """¿Sirve el armado? Con m² impresos, no debe alejarse más de 25 % del total."""
    if not result:
        return False
    if not areas:
        return True
    from app.modules.quote_engine.vision_cotas import area_check

    check = area_check({"plan_areas_m2": areas, **result})
    return bool(check) and check["diff_pct"] <= MAX_FALLBACK_DIFF_PCT
