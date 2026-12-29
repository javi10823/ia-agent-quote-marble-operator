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


# Cantidad de fletes escrita por el operador: «× 5 fletes», «5 viajes», «flete × 3», «un flete», «× 1 UNO SOLO».
_CON_NUMERO = (
    r"flete[s]?\s*[×x]\s*(\d+)",
    r"[×x]\s*(\d+)\s*flete",
    r"(\d+)\s*flete[s]?\b",
    r"(\d+)\s*viaje[s]?\b",
    r"\bflete[s]?\b[^\n.;,]{0,80}?[×x]\s*(\d+)\b",  # «Flete + toma de medidas × 1 UNO SOLO»
    r"[×x]\s*(\d+)[^\n.;,]{0,40}?\bflete[s]?\b",
)
_EN_PALABRAS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
                "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}
_UNO_MAS = re.compile(r"\b(?:flete|viaje)s?\s+(?:m[aá]s|extra|adicional)", re.IGNORECASE)


# «3 en vez de 5 fletes»: el 5 es el que se deja, no el total.
_REEMPLAZADO = re.compile(r"\ben\s+(?:vez|lugar)\s+de\s+\d+", re.IGNORECASE)


def fletes_en_texto(texto: str) -> int | None:
    texto = _REEMPLAZADO.sub("", texto or "")
    for rx in _CON_NUMERO:
        m = re.search(rx, texto or "", re.IGNORECASE)
        if m and 1 <= int(m.group(1)) <= 50:
            return int(m.group(1))
    for palabra, n in _EN_PALABRAS.items():
        if re.search(rf"\b{palabra}\s+(?:flete|viaje)s?\b", texto or "", re.IGNORECASE):
            return n
    if re.search(r"\b(?:uno?|un)\s+sol[oa]\b", texto or "", re.IGNORECASE) and re.search(
            r"\bfletes?\b", texto or "", re.IGNORECASE):
        return 1
    return None


def fletes_del_mensaje(mensaje: str) -> int | None:
    """El total que dice el mensaje actual. «Un flete más» no es un total: no se toma."""
    return None if _UNO_MAS.search(mensaje or "") else fletes_en_texto(mensaje)


def pide_fletes(mensaje: str) -> bool:
    """El mensaje actual pide fletes con cantidad («poné 2 fletes»). «Lo retira en un viaje» no es eso."""
    return bool(fletes_del_mensaje(mensaje)) and not _SIN_FLETE.search(mensaje or "") and bool(
        re.search(r"\bfletes?\b", mensaje or "", re.IGNORECASE))
