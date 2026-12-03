"""Motivos de las correcciones del operador al despiece.

Cuando el operador edita una medida, agrega una pieza o borra una, la pantalla
le pregunta por qué con motivos de un clic. Acá viven los motivos válidos, la
validación y el resumen que dice dónde se equivoca más la IA.
Función pura: sin DB ni LLM.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

ACTIONS = ("edit", "add", "delete", "calc_edit", "calc_delete")

REASONS: dict[str, dict[str, str]] = {
    "edit": {
        "no_estaba_en_plano": "La medida no estaba en el plano",
        "leyo_mal": "La IA leyó mal la cota",
        "cliente_cambio": "El cliente cambió la medida",
        "otro": "Otro motivo",
    },
    "add": {
        "ia_no_la_vio": "La IA no vio la pieza",
        "faltaba_en_plano": "Faltaba en el plano / brief",
        "cliente_agrego": "El cliente la agregó",
        "otro": "Otro motivo",
    },
    # Correcciones del paso 4 (Cálculo): precio / cantidad / línea eliminada.
    "calc_edit": {
        "precio_distinto": "El precio acordado es distinto al del catálogo",
        "calculo_mal": "El sistema calculó mal la cantidad",
        "cliente_cambio": "El cliente cambió lo pedido",
        "otro": "Otro motivo",
    },
    "calc_delete": {
        "no_aplica": "No aplica a esta obra",
        "duplicada": "Estaba duplicada",
        "no_se_cobra": "No se cobra / bonificado",
        "otro": "Otro motivo",
    },
    "delete": {
        "no_existe_en_plano": "No existe en el plano",
        "duplicada": "Estaba duplicada",
        "no_se_cotiza": "No se cotiza",
        "otro": "Otro motivo",
    },
}

MAX_NOTE = 300
MAX_PER_QUOTE = 300


class InvalidFeedback(ValueError):
    pass


def build_entry(
    *,
    action: str,
    reason: str,
    piece_id: str,
    piece_label: str = "",
    note: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
    was_flagged: bool = False,
    now: datetime | None = None,
) -> dict:
    if action not in ACTIONS:
        raise InvalidFeedback(f"acción inválida: {action}")
    if reason not in REASONS[action]:
        raise InvalidFeedback(f"motivo inválido para {action}: {reason}")
    if not piece_id:
        raise InvalidFeedback("falta piece_id")
    return {
        "action": action,
        "reason": reason,
        "piece_id": str(piece_id)[:80],
        "piece_label": (piece_label or "")[:120],
        "note": (note or "").strip()[:MAX_NOTE] or None,
        "before": before or None,
        "after": after or None,
        "was_flagged": bool(was_flagged),
        "at": (now or datetime.now(timezone.utc)).isoformat(),
    }


def append_entry(breakdown: dict | None, entry: dict) -> dict:
    """Devuelve un breakdown nuevo con la corrección agregada (tope por presupuesto)."""
    bd = dict(breakdown or {})
    items = list(bd.get("correction_feedback") or [])
    items.append(entry)
    bd["correction_feedback"] = items[-MAX_PER_QUOTE:]
    return bd


def summarize(breakdowns: list[dict | None]) -> dict:
    """Cuántas correcciones hubo y por qué, para ver dónde falla la IA."""
    entries = [e for bd in breakdowns for e in ((bd or {}).get("correction_feedback") or [])]
    by_action = Counter(e.get("action") for e in entries)
    by_reason = Counter(f'{e.get("action")}:{e.get("reason")}' for e in entries)
    flagged = [e for e in entries if e.get("was_flagged")]
    return {
        "total": len(entries),
        "por_accion": dict(by_action),
        "por_motivo": dict(by_reason.most_common()),
        # ¿las piezas marcadas VERIFICAR eran las que de verdad había que corregir?
        "corregidas_que_estaban_marcadas": len(flagged),
        "corregidas_sin_marca": len(entries) - len(flagged),
    }
