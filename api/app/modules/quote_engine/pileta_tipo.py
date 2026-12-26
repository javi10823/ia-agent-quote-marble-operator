"""Tipo de pileta que dice el operador: la decide el texto, no el modelo.

Prueba 30/11: «Bacha de apoyo (agujero)» se cobró como «agujero y pegado» de pileta empotrada
(+$22.050). Una pileta de apoyo solo lleva agujero. Función pura.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

_APOYO = re.compile(
    r"\b(?:bacha|pileta|lavatorio|cuenco)s?\s+(?:de\s+|para\s+)?apoyo\b|\bde\s+apoyo\b|\bsobre\s*mesada\b|\bsobrepuest[ao]s?\b",
    re.IGNORECASE,
)
_OTRA = re.compile(
    r"\b(?:bacha|pileta|lavatorio)s?\s+(?:es\s+|va\s+)?integrad[ao]|empotrad|bajo\s*mesada|\bjohnson\b|\bluxor\b|\b[a-z]{1,2}\d{2,3}[a-z]?\b|pegad[oa]\b|agujero\s+y\s+pegado",
    re.IGNORECASE,
)


# Pileta integrada: la arma el taller con el mismo material. Código del cálculo: «integrada» (la variante de la
# configuración) o «integrada_<variante>» si el plano o el operador nombran una.
VARIANTES_INTEGRADA = {"recta": "recta", "a45": "a 45", "desague_oculto": "desagüe oculto"}


def es_integrada(valor: Any) -> bool:
    return "integr" in str(valor or "").lower()


def _variante_nombrada(valor: Any) -> str | None:
    t = "".join(c for c in unicodedata.normalize("NFD", str(valor or "").lower()) if unicodedata.category(c) != "Mn")
    return "desague_oculto" if "oculto" in t else "a45" if "45" in t else "recta" if "recta" in t else None


def codigo_integrada(valor: Any) -> str:
    """«Integrada a 45» → «integrada_a45»; sin variante nombrada → «integrada»."""
    v = _variante_nombrada(valor)
    return f"integrada_{v}" if v else "integrada"


def etiqueta_integrada(valor: Any) -> str:
    v = _variante_nombrada(valor)
    return f"Integrada {VARIANTES_INTEGRADA[v]}" if v else "Integrada"


def variante_integrada(valor: Any) -> str:
    """La variante que se cobra: la nombrada o, si no hay, la de `pileta_integrada.variante_por_defecto`."""
    from app.core import company_config

    v = _variante_nombrada(valor)
    if v is None:
        v = str(company_config.get("pileta_integrada.variante_por_defecto", "recta") or "").strip()
    return v if v in VARIANTES_INTEGRADA else "recta"


def integrada_vigente(guardada: Any, propuesta: Any, mensaje: str) -> str | None:
    """Código que corresponde si el presupuesto ya tiene una integrada y el modelo propone otra cosa; None = lo del modelo.

    El modelo solo la puede cambiar si el mensaje de este turno habla del tipo de pileta."""
    if not es_integrada(guardada) or _OTRA_NO_INTEGRADA.search(mensaje) or _APOYO.search(mensaje):
        return None
    if es_integrada(propuesta) and _variante_nombrada(propuesta) and habla_de_integrada(mensaje):
        return None
    return codigo_integrada(guardada)


_VARIANTE_EN_TEXTO = re.compile(r"\brecta\b|\ba\s*45\b|\b45\s*(?:°|º|grados)|desag[uü]e\s+oculto", re.IGNORECASE)


def habla_de_integrada(mensaje: str) -> bool:
    """El mensaje habla de la pileta integrada o nombra una variante («que sea a 45»)."""
    return es_integrada(mensaje) or bool(_VARIANTE_EN_TEXTO.search(mensaje or ""))


_OTRA_NO_INTEGRADA = re.compile(r"empotrad|bajo\s*mesada|\bjohnson\b|\bluxor\b|pegad[oa]\b", re.IGNORECASE)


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
