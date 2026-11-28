"""Medidas que el operador o el cliente escribió en el brief, en metros.

Sirven de respaldo al leer un plano: si la IA lee 2.15 m pero el brief dice
"2,05 x 0,60", la medida de la IA no tiene respaldo y se marca VERIFICAR.
Función pura: sin DB ni LLM.

Reglas (conservadoras, para no tomar teléfonos, espesores ni cantidades):
- "A x B" con unidad opcional: ambos son medidas ("2,40 x 0,60", "240x60 cm").
- Un número suelto solo cuenta con unidad m / mts / cm.
- mm (espesores como "20mm") se ignoran.
- Sin unidad: hasta 10 se toma como metros, más de 10 como centímetros.
"""
from __future__ import annotations

import re

_NUM = r"\d{1,4}(?:[.,]\d{1,3})?"
_UNIT = r"(?:\s*(mts?|metros?|m|cm|mm)\b)?"
_PAIR = re.compile(rf"(?<![\d.,])({_NUM}){_UNIT}\s*[x×*]\s*({_NUM}){_UNIT}", re.IGNORECASE)
_SINGLE = re.compile(rf"(?<![\d.,x×*])({_NUM})\s*(mts?|metros?|cm|m)\b(?!\s*[x×*])", re.IGNORECASE)

MAX_M = 20.0


def _to_m(raw: str, unit: str | None) -> float | None:
    value = float(raw.replace(",", "."))
    unit = (unit or "").lower()
    if unit == "mm":
        return None
    if unit == "cm":
        value /= 100
    elif unit == "":
        if value > 10:
            value /= 100
    return round(value, 3) if 0 < value <= MAX_M else None


def brief_measures_m(text: str | None) -> list[float]:
    """Medidas del texto en metros, sin repetir, en orden de aparición."""
    found: list[float] = []
    for m in _PAIR.finditer(text or ""):
        a, ua, b, ub = m.group(1), m.group(2), m.group(3), m.group(4)
        # La unidad de un lado vale para el otro: "240x60 cm".
        ua, ub = ua or ub, ub or ua
        for raw, unit in ((a, ua), (b, ub)):
            v = _to_m(raw, unit)
            if v is not None and v not in found:
                found.append(v)
    for m in _SINGLE.finditer(text or ""):
        v = _to_m(m.group(1), m.group(2))
        if v is not None and v not in found:
            found.append(v)
    return found
