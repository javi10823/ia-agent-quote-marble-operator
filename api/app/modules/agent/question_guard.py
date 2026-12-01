"""Una pregunta del operador ("¿por qué cobraste corte 45?") se responde; no se ejecuta.

Antes el chat de sección tomaba una pregunta como una orden: decía "lo saco", volcaba el paso de
validación entero y recalculaba. Acá se decide con reglas fijas (sin IA) si el mensaje es solo una
pregunta; en ese caso el agente no tiene las herramientas que modifican el presupuesto.
"""
from __future__ import annotations

import re

# Herramientas que cambian el presupuesto o generan documentos.
MUTATING_TOOLS = {"calculate_quote", "update_quote", "patch_quote_mo", "generate_documents"}

_PREFIX = re.compile(r"^\s*(\[[A-Z_]+:[^\]]*\]\s*)+")
_ORDER = re.compile(
    r"\b(sac[aá]|saque|quit[aá]|borr[aá]|elimin[aá]|agreg[aá]|sum[aá]|pon[eé]|cambi[aá]|modific[aá]|"
    r"actualiz[aá]|recalcul[aá]|calcul[aá]|cotiz[aá]|gener[aá]|arm[aá]|hac[eé]|us[aá]|dej[aá]|corrig[eé]|"
    r"reemplaz[aá]|aplic[aá]|incluí|inclui|excluí|exclui)\b",
    re.IGNORECASE,
)
_QUESTION_START = re.compile(
    r"^\s*¿|^\s*(por\s?qu[eé]|porque|c[oó]mo|cu[aá]nto|cu[aá]l|qu[eé]|de d[oó]nde|explic\w*|cu[aá]ndo|d[oó]nde)\b",
    re.IGNORECASE,
)

QUESTION_ADDENDUM = (
    "\n\nEl operador hizo una PREGUNTA, no dio una orden. Respondé solo con texto, en prosa breve y en "
    "español rioplatense: sin tablas y sin volcar el paso de validación. No modifiques nada del presupuesto "
    "y no digas que lo vas a modificar. Explicá desde el desglose y las reglas de negocio; si no sabés por "
    "qué se cobró algo, decilo. Si te parece que hay que cambiar algo, proponelo y esperá que el operador lo pida."
)


def is_pure_question(message: str | None) -> bool:
    text = _PREFIX.sub("", message or "").strip()
    if not text or len(text) > 400:
        return False
    if _ORDER.search(text):
        return False
    return "?" in text or bool(_QUESTION_START.search(text))


def with_question_addendum(system_prompt):
    """El prompt del sistema es una lista de bloques (con cache_control); a veces un texto. Suma el aviso sin romper el caché."""
    if isinstance(system_prompt, list):
        return [*system_prompt, {"type": "text", "text": QUESTION_ADDENDUM.strip()}]
    return f"{system_prompt or ''}{QUESTION_ADDENDUM}"
