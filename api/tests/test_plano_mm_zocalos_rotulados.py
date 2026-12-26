"""Plano acotado en mm (enteros 4300/1500/620) y zócalos escritos como rótulo en varios lados.

Caso c09 del banco (`bench-planos/c09-cocina-l-mm`): L de 4,30 + retorno, «ZOCALOS 6 CMS ALTO» escrito
tres veces (una en vertical). Antes el extractor devolvía cero cotas y perdía el «6 CMS ALTO».
"""
from __future__ import annotations

from pathlib import Path

import pdfplumber
import pytest

from app.modules.quote_engine.cotas_extractor import extract_cotas_from_drawing, extract_specs_from_table
from app.modules.quote_engine.scanned_plan_pieces import hint_zocalos_rotulados, zocalos_rotulados

PLANO = Path(__file__).resolve().parents[2] / "bench-planos" / "c09-cocina-l-mm" / "plano.pdf"


@pytest.fixture(scope="module")
def pagina():
    with pdfplumber.open(PLANO) as pdf:
        yield pdf.pages[0]


def test_cotas_enteras_en_mm_se_pasan_a_metros(pagina):
    cotas = extract_cotas_from_drawing(pagina, table_x0=float(pagina.width), dpi=200)
    # Medidas distintas (una cota puede repetirse: 0,62 está dos veces en el plano).
    assert sorted({c.value for c in cotas}) == [0.62, 1.5, 4.3]


def test_el_rotulo_de_zocalo_conserva_su_alto_y_se_repite_por_lado(pagina):
    specs = extract_specs_from_table(pagina, table_x0=float(pagina.width))
    zoc = [s for s in specs if "ZOCALOS" in s]
    assert zoc == ["ZOCALOS 6 CMS ALTO"] * 3  # incluida la que está escrita en vertical
    assert any("GRIS MARA" in s for s in specs)


def test_cuenta_solo_rotulos_cortos_de_zocalo():
    notas = ["ZOCALOS 6 CMS ALTO", "ZOCALOS 6 CMS ALTO", "LOS ENCUENTRO DE LOS ZÓCALOS EN LAS ARISTAS SON A 45", "BACHA"]
    assert zocalos_rotulados(notas) == 2
    assert "2 veces" in hint_zocalos_rotulados(notas)


@pytest.mark.parametrize("notas", [None, [], ["ZOCALOS 6 CMS ALTO"], ["ZOCALO", "GRANITO"]])
def test_sin_repeticion_no_hay_aviso(notas):
    assert hint_zocalos_rotulados(notas) == ""
