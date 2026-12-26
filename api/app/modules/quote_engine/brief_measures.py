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


_CANTIDADES = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6}
_ANTES_N = re.compile(
    rf"(\d{{1,2}}|{'|'.join(_CANTIDADES)})\s+(?:mesadas?|tramos?|piezas?|vanitor\w+|islas?)\b[^\d.,;:]{{0,25}}$", re.IGNORECASE)
_DESPUES_N = re.compile(r"^\s*\(?\s*[x×]\s*(\d{1,2})\b(?![.,]?\d)", re.IGNORECASE)
# Separadores de frase: la coma o el punto de una frase, no el decimal («0,60»).
_CORTE_FRASE = re.compile(r"[;:\n]|[,.](?!\d)")
RECORTE_MAX_M = 0.9  # solo si la config no lo trae


def _repeticiones(t: str, ini: int, fin: int) -> int:
    """«2 mesadas de 2,00 x 0,60» / «2,00 x 0,60 (×2)»: cuántas piezas iguales dice el texto para este par."""
    antes = _ANTES_N.search(t[max(0, ini - 45):ini])
    if antes:
        n = antes.group(1).lower()
        return max(1, int(n) if n.isdigit() else _CANTIDADES[n])
    despues = _DESPUES_N.match(t[fin:fin + 12])
    return max(1, int(despues.group(1))) if despues else 1


def _medidas(text: str | None, excluir: tuple[str, ...] = (), recorte_max: float | None = None) -> tuple[list[tuple[float, float]], list[float]]:
    """(pares «A x B», medidas sueltas) del texto, en metros y en orden de aparición. Una medida de recorte («bacha 52x37»,
    «anafe 60 cm») no cuenta: la palabra de `excluir` tiene que ir pegada a la medida (en la misma frase, sin otra medida en
    el medio) y la medida tiene que ser chica (`recorte_max`): «mesada con bacha 2,40 x 0,60» sigue siendo una mesada."""
    t = text or ""
    tope = RECORTE_MAX_M if recorte_max is None else recorte_max
    palabras = [re.compile(rf"\b{re.escape(w)}\b", re.IGNORECASE) for w in excluir if w]

    def _excluida(pos: int, *valores: float) -> bool:
        if max(valores) > tope:
            return False
        tramo = re.split(r"\d", _CORTE_FRASE.split(t[max(0, pos - 25):pos])[-1])[-1]
        return any(rx.search(tramo) for rx in palabras)

    pares: list[tuple[float, float]] = []
    sueltas: list[float] = []
    ocupado: list[tuple[int, int]] = []
    for rx in (_PAIR, _PAIR_Y):
        for m in rx.finditer(t):
            if any(m.start() < e and s < m.end() for s, e in ocupado):
                continue
            a, ua, b, ub = m.group(1), m.group(2), m.group(3), m.group(4)
            # La unidad de un lado vale para el otro («240x60 cm») salvo «cm» en un lado que ya tiene sentido en metros:
            # «2,60 x 60 cm» no es 2,6 cm.
            ua = ua or (ub if (ub or "").lower() != "cm" else None)
            ub = ub or (ua if (ua or "").lower() != "cm" else None)
            va, vb = _to_m(a, ua), _to_m(b, ub)
            if va is None or vb is None:
                continue
            ocupado.append((m.start(), m.end()))
            if _excluida(m.start(), va, vb):
                continue
            pares.extend([(va, vb)] * _repeticiones(t, m.start(), m.end()))
    for m in _SINGLE.finditer(t):
        if any(m.start() < e and s < m.end() for s, e in ocupado):
            continue
        v = _to_m(m.group(1), m.group(2) if m.group(2).lower() != "ml" else "m")
        if v is not None and not _excluida(m.start(), v):
            sueltas.append(v)
    for m in _EN_PALABRAS.finditer(t):
        v = float(_UNIDADES[m.group(1).lower()])
        if m.group(2):
            v += (_DECENAS[m.group(2).lower()] + (_UNIDADES[m.group(3).lower()] if m.group(3) else 0)) / 100
        if not _excluida(m.start(), v):
            sueltas.append(round(v, 3))
    return pares, sueltas


def brief_medidas(text: str | None, excluir: tuple[str, ...] = (), recorte_max: float | None = None) -> tuple[list[tuple[float, float]], list[float]]:
    """(pares «largo x prof», medidas sueltas) del texto en metros. Ver `_medidas`."""
    return _medidas(text, excluir, recorte_max)


def brief_measures_m(text: str | None) -> list[float]:
    """Medidas del texto en metros, sin repetir, en orden de aparición."""
    pares, sueltas = _medidas(text)
    found: list[float] = []
    for v in [x for par in pares for x in par] + sueltas:
        if v not in found:
            found.append(v)
    return found
