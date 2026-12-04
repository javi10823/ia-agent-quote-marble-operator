"""Planos sintéticos (scripts/gen_planos_sinteticos.py) que rompían el extractor de cotas:
unidades pegadas o sueltas ("1.50m", "320 cm"), planos en cm con pocas cotas, "L=" y hojas
con /Rotate. Se compara por conjunto: pdfplumber 0.11.4 (producción) duplica algunas cotas."""
import json
from pathlib import Path

import pdfplumber
import pytest

from app.modules.quote_engine.cotas_extractor import extract_cotas_from_drawing

FIX = Path(__file__).parent / "fixtures" / "variantes"
CASOS = ["v01", "v05", "v07", "v08", "v17", "v20"]
# v03, v13 y v18 (planos en cm con solo 4 cotas enteras) no se leen por texto: MIN_CM_COTAS = 6
# es una decisión de riesgo (test_pocos_enteros_no_alcanzan_para_decidir_cm); cae a lectura por visión.
# v20: un "400" girado sin unidad clara no se lee todavía (limitación conocida).
CONOCIDOS = {"v20": {0.4}}


def _leer(n):
    with pdfplumber.open(FIX / f"{n}.pdf") as pdf:
        pg = pdf.pages[0]
        return {round(c.value, 2) for c in extract_cotas_from_drawing(pg, table_x0=float(pg.width), dpi=200)}


@pytest.mark.parametrize("n", CASOS)
def test_lee_todas_las_cotas_de_la_verdad(n):
    verdad = {round(x, 2) for x in json.loads((FIX / f"{n}.json").read_text())["cotas_m"]}
    faltan = verdad - _leer(n) - CONOCIDOS.get(n, set())
    assert not faltan, f"{n}: faltan {sorted(faltan)}"


def test_zocalo_10_cm_no_es_una_cota():
    # v01 dice "ZÓCALO 10 cm": es una especificación, no una medida del dibujo.
    assert 0.1 not in _leer("v01")
