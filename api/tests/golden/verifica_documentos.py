"""Comprobaciones reutilizables de los PDF/Excel emitidos contra el cálculo que ve la pantalla (`GET /calculation`).

Nada de acá usa los formateadores de la app (`_fmt_*`): los números del PDF se leen con la regex de flujo.numeros_ar
y las cantidades se comparan como números."""
from __future__ import annotations

import re

import pytest

from tests.golden import flujo as F


def lineas_vivas(calc: dict) -> list[dict]:
    return [x for x in calc["lines"] if not x.get("deleted")]


def totales(calc: dict) -> tuple[float, float]:
    """(total en pesos, total en dólares) sumando las líneas no borradas de cada moneda."""
    vivas = lineas_vivas(calc)
    return (sum(x["total"] for x in vivas if x["currency"] == "ARS"), sum(x["total"] for x in vivas if x["currency"] == "USD"))


def filas_excel(celdas) -> dict[int, dict[str, object]]:
    filas: dict[int, dict[str, object]] = {}
    for coord, valor in celdas:
        col, fila = re.match(r"[^!]+!([A-Z]+)(\d+)$", coord).groups()
        filas.setdefault(int(fila), {})[col] = valor
    return filas


def _num(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        ns = F.numeros_ar(v)
        return ns[0] if len(ns) == 1 else None
    return None


def verificar_contra_calculo(calc: dict, texto_pdf: str, celdas) -> None:
    """Cada línea no borrada del cálculo aparece en el PDF y en el Excel con su cantidad y su total; los totales coinciden."""
    nums_pdf = F.numeros_ar(texto_pdf)
    filas = filas_excel(celdas)
    for x in lineas_vivas(calc):
        rot = x["label"].lower()
        assert rot in texto_pdf.lower(), f"PDF sin la línea «{x['label']}»"
        for esperado in (x["qty"], x["unitPrice"], x["total"]):
            assert any(abs(n - esperado) < 0.005 for n in nums_pdf), f"PDF sin el número {esperado} de «{x['label']}»"
        candidatas = [f for f in filas.values() if rot in str(f.get("A", "")).lower()]
        assert candidatas, f"Excel sin la línea «{x['label']}»"
        f = candidatas[0]
        assert _num(f.get("D")) == pytest.approx(x["qty"]), f"Excel: cantidad de «{x['label']}»: {f.get('D')!r}"
        unit = _num(f.get("E"))
        assert unit == pytest.approx(x["unitPrice"]), f"Excel: unitario de «{x['label']}»: {f.get('E')!r}"
        total_xl = _num(f.get("F")) if not str(f.get("F", "")).startswith("=") else _num(f.get("D")) * unit
        assert total_xl == pytest.approx(x["total"], abs=1.0), f"Excel: total de «{x['label']}»: {f.get('F')!r}"

    total_ars, total_usd = totales(calc)
    # Excel: la fila «Total PESOS» y la leyenda «PRESUPUESTO TOTAL» (si hay pesos)
    if total_ars:
        fila_total = next(f for f in filas.values() if str(f.get("E", "")).strip().lower() == "total pesos")
        assert _num(fila_total["F"]) == pytest.approx(total_ars, abs=1.0)
    leyenda_xl = next(str(v) for _c, v in celdas if str(v).startswith("PRESUPUESTO TOTAL"))
    leyenda_pdf = next(l for l in texto_pdf.splitlines() if l.startswith("PRESUPUESTO TOTAL"))
    for leyenda in (leyenda_xl, leyenda_pdf):
        ns = F.numeros_ar(leyenda)
        assert total_ars in ns and total_usd in ns, f"leyenda de total: {leyenda!r} vs ARS {total_ars} USD {total_usd}"
    if total_ars:
        m = re.search(r"Total PESOS\s*\$?\s*([\d.]+,\d+)", texto_pdf)
        assert m and F.numeros_ar(m.group(1))[0] == pytest.approx(total_ars, abs=1.0)


def sin_materiales_ajenos(texto_pdf: str, celdas, ajenos: list[str]) -> None:
    todo_xl = "\n".join(str(v) for _c, v in celdas).upper()
    for a in ajenos:
        assert a.upper() not in texto_pdf.upper(), f"el PDF menciona «{a}»"
        assert a.upper() not in todo_xl, f"el Excel menciona «{a}»"
