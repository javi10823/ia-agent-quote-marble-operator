"""`skip_flete` (no cobrar flete) lo decide el operador, no el modelo.

Prueba 30/11: el brief decía «flete a Funes» y el modelo mandó `skip_flete: true`; el presupuesto
salió sin flete. Solo se acepta sin flete si el operador dijo que el cliente retira o que no lleva
flete. Función pura.
"""
from __future__ import annotations

import re

_SIN_FLETE = re.compile(
    r"\b(?:retir(?:a|an|o|amos|ar|ado)|pasa(?:n)?\s+a\s+buscar|(?:lo|la|los|las)\s+busca(?:n)?|"
    r"sin\s+flete|no\s+(?:lleva|necesita|quiere|cobrar?)\s+(?:el\s+)?flete|"
    r"en\s+f[aá]brica|en\s+(?:el\s+)?taller)\b",
    re.IGNORECASE,
)


def authorize_skip_flete(llm_value, operator_text: str) -> tuple[bool, str | None]:
    """(valor a usar, aviso). Un `skip_flete=True` sin pedido del operador se descarta."""
    if not llm_value:
        return False, None
    if _SIN_FLETE.search(operator_text or ""):
        return True, None
    return False, (
        "Se cobró el flete: nada en el pedido dice que el cliente retire o que no lleve flete. "
        "Si va sin flete, decilo explícito (\"retira en fábrica\" o \"sin flete\")."
    )


_NUMEROS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
            "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}
_N = r"(\d{1,2}|" + "|".join(_NUMEROS) + r")"
_CANTIDAD = (
    re.compile(rf"\b{_N}\s+(?:sol[oa]\s+)?(?:fletes?|viajes?)\b", re.IGNORECASE),
    re.compile(rf"\b(?:fletes?|viajes?)\s*(?::|x|×|=|son|sean|a)\s*{_N}\b(?!\s*(?:km|%|hs))", re.IGNORECASE),
)


def fletes_en_mensaje(mensaje: str) -> int | None:
    """Cantidad de fletes que el operador escribe en ESTE mensaje («que sean 3 viajes»), o None."""
    for rx in _CANTIDAD:
        m = rx.search(mensaje or "")
        if m:
            v = m.group(1).lower()
            n = _NUMEROS.get(v) or int(v)
            if 1 <= n <= 50:
                return n
    return None
