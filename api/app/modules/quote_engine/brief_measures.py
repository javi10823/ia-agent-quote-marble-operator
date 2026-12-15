"""Medidas que el operador o el cliente escribió en el brief, en metros.

Sirven de respaldo al leer un plano: si la IA lee 2.15 m pero el brief dice
"2,05 x 0,60", la medida de la IA no tiene respaldo y se marca VERIFICAR.
Función pura: sin DB ni LLM.

Reglas (conservadoras, para no tomar teléfonos, espesores ni cantidades):
- "A x B" con unidad opcional: ambos son medidas ("2,40 x 0,60", "240x60 cm").
- Un número suelto solo cuenta con unidad m / mts / cm.
- mm (espesores como "20mm") se ignoran.
- Sin unidad: hasta 10 se toma como metros, más de 10 como centímetros.
- También: «2,60 por 0,60», «2,60 y 0,60 de fondo» (un par) y «dos metros sesenta» (una medida).
"""
from __future__ import annotations

import re

_NUM = r"\d{1,4}(?:[.,]\d{1,3})?"
_UNIT = r"(?:\s*(mts?|metros?|m|cm|mm)\b)?"
_PAIR = re.compile(rf"(?<![\d.,])({_NUM}){_UNIT}\s*(?:[x×*]|\bpor\b)\s*({_NUM}){_UNIT}", re.IGNORECASE)
_SINGLE = re.compile(rf"(?<![\d.,x×*])({_NUM})\s*(mts?|metros?|cm|ml|m)\b(?!\s*(?:[x×*]|por\b))", re.IGNORECASE)
# «2,60 y 0,60 de fondo» / «2,60 de largo y 0,60 de profundidad»: el segundo número lo dice una palabra de medida.
_PAIR_Y = re.compile(
    rf"(?<![\d.,])({_NUM}){_UNIT}(?:\s+de\s+largo)?\s+y\s+({_NUM}){_UNIT}\s+de\s+(?:fondo|profundidad|prof\.?|ancho)\b", re.IGNORECASE)
_UNIDADES = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
             "nueve": 9, "diez": 10}
_DECENAS = {"diez": 10, "veinte": 20, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70,
            "ochenta": 80, "noventa": 90}
# «dos metros sesenta» = 2,60 · «un metro veinte y cinco» = 1,25 · «tres metros» = 3
_EN_PALABRAS = re.compile(
    rf"\b({'|'.join(_UNIDADES)})\s+metros?(?:\s+({'|'.join(_DECENAS)})(?:\s+y\s+({'|'.join(k for k, v in _UNIDADES.items() if v < 10)}))?)?\b",
    re.IGNORECASE)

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


def _medidas(text: str | None, excluir: tuple[str, ...] = ()) -> tuple[list[tuple[float, float]], list[float]]:
    """(pares «A x B», medidas sueltas) del texto, en metros y en orden de aparición. Las que vienen justo después de
    una palabra de `excluir` («bacha 52x37», «anafe 60 cm») no cuentan: son recortes, no piezas."""
    t = text or ""
    palabras = [re.compile(rf"\b{re.escape(w)}\b", re.IGNORECASE) for w in excluir if w]

    def _excluida(pos: int) -> bool:
        return any(rx.search(t[max(0, pos - 25):pos]) for rx in palabras)

    pares: list[tuple[float, float]] = []
    sueltas: list[float] = []
    ocupado: list[tuple[int, int]] = []
    for rx in (_PAIR, _PAIR_Y):
        for m in rx.finditer(t):
            if _excluida(m.start()) or any(m.start() < e and s < m.end() for s, e in ocupado):
                continue
            a, ua, b, ub = m.group(1), m.group(2), m.group(3), m.group(4)
            ua, ub = ua or ub, ub or ua  # La unidad de un lado vale para el otro: "240x60 cm".
            va, vb = _to_m(a, ua), _to_m(b, ub)
            if va is not None and vb is not None:
                pares.append((va, vb))
                ocupado.append((m.start(), m.end()))
    for m in _SINGLE.finditer(t):
        if _excluida(m.start()) or any(m.start() < e and s < m.end() for s, e in ocupado):
            continue
        v = _to_m(m.group(1), m.group(2) if m.group(2).lower() != "ml" else "m")
        if v is not None:
            sueltas.append(v)
    for m in _EN_PALABRAS.finditer(t):
        if _excluida(m.start()):
            continue
        v = float(_UNIDADES[m.group(1).lower()])
        if m.group(2):
            v += (_DECENAS[m.group(2).lower()] + (_UNIDADES[m.group(3).lower()] if m.group(3) else 0)) / 100
        sueltas.append(round(v, 3))
    return pares, sueltas


def brief_medidas(text: str | None, excluir: tuple[str, ...] = ()) -> tuple[list[tuple[float, float]], list[float]]:
    """(pares «largo x prof», medidas sueltas) del texto en metros. Ver `_medidas`."""
    return _medidas(text, excluir)


def brief_measures_m(text: str | None) -> list[float]:
    """Medidas del texto en metros, sin repetir, en orden de aparición."""
    pares, sueltas = _medidas(text)
    found: list[float] = []
    for v in [x for par in pares for x in par] + sueltas:
        if v not in found:
            found.append(v)
    return found
