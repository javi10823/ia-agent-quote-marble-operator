"""Tipo de pileta que dice el operador: la decide el texto, no el modelo.

Prueba 30/11: «Bacha de apoyo (agujero)» se cobró como «agujero y pegado» de pileta empotrada
(+$22.050). Una pileta de apoyo solo lleva agujero. Función pura.
"""
from __future__ import annotations

import re

_APOYO = re.compile(
    r"\b(?:bacha|pileta|lavatorio|cuenco)s?\s+(?:de\s+|para\s+)?apoyo\b|\bde\s+apoyo\b|\bsobre\s*mesada\b|\bsobrepuest[ao]s?\b",
    re.IGNORECASE,
)
_OTRA = re.compile(
    r"empotrad|bajo\s*mesada|\bjohnson\b|\bluxor\b|\b[a-z]{1,2}\d{2,3}[a-z]?\b|pegad[oa]\b|agujero\s+y\s+pegado",
    re.IGNORECASE,
)


def forced_pileta_tipo(text: str | None) -> str | None:
    """'apoyo' si el texto habla de una pileta de apoyo y de ningún otro tipo; si no, None."""
    t = text or ""
    if _APOYO.search(t) and not _OTRA.search(t):
        return "apoyo"
    return None


def notas_del_plano_text(quote_breakdown: dict | None) -> str:
    """Notas escritas en un plano escaneado (guardadas por la lectura), en minúscula, para sumarlas al texto del pedido."""
    dual = (quote_breakdown or {}).get("dual_read_result") or {}
    notas = dual.get("notas_del_plano") if isinstance(dual, dict) else None
    return " ".join(str(n) for n in notas or []).lower()
