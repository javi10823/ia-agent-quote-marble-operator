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


_APOYO_CANT = re.compile(r"\b(?:bacha|pileta|lavatorio|cuenco)s?\s+(?:de\s+|para\s+)?apoyo\b", re.IGNORECASE)
_EMPOTRADA = re.compile(
    r"\bpileta\b[^.;\n]{0,40}?(?:empotrad|bajo\s*mesada|johnson|luxor)|(?:empotrad|johnson|luxor)[^.;\n]{0,20}?\bpileta\b",
    re.IGNORECASE,
)


def mezcla_piletas(text: str | None) -> dict | None:
    """El pedido pide piletas de apoyo Y de otro tipo (ej: cocina con Johnson + lavadero con bacha de apoyo).

    El cálculo tiene UN tipo de pileta por presupuesto: sin esto, la de apoyo se cobraba como «agujero y pegado»
    (y la Johnson doble como 2 pegados). Devuelve {"apoyo": n, "empotradas": m} o None si no hay mezcla.
    «x2 bachas de apoyo» cuenta 2. Una Johnson doble es UNA pileta (un pegado). Función pura.
    """
    t = text or ""
    apoyo = 0
    for m in _APOYO_CANT.finditer(t):
        previo = t[max(0, m.start() - 8):m.start()]
        n = re.search(r"[x×]\s*(\d+)\s*$", previo, re.IGNORECASE)
        apoyo += int(n.group(1)) if n else 1
    empotradas = len(_EMPOTRADA.findall(t))
    if apoyo and empotradas:
        return {"apoyo": apoyo, "empotradas": empotradas}
    return None
