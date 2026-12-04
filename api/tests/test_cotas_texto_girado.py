"""Texto girado 180° (hoja vertical exportada con /Rotate 270): los dígitos vienen
en orden inverso y se partían en caracteres sueltos, perdiendo todas las cotas.
Los fixtures son c10 y c11 del banco con /Rotate 270. Se compara por conjunto: pdfplumber 0.11.4 (producción) duplica algunas cotas."""
from pathlib import Path

import pdfplumber

from app.modules.quote_engine.cotas_extractor import extract_cotas_from_drawing

FIX = Path(__file__).parent / "fixtures"


def _valores(pdf_path):
    with pdfplumber.open(pdf_path) as pdf:
        pg = pdf.pages[0]
        return {round(c.value, 2) for c in extract_cotas_from_drawing(pg, table_x0=float(pg.width), dpi=200)}


def test_c10_rotado_270_lee_las_mismas_cotas():
    assert {0.35, 0.61, 0.63, 0.65, 1.46, 1.8}.issubset(_valores(FIX / "plano_c10_rot270.pdf"))


def test_c11_rotado_270_lee_la_cocina_de_5m_y_los_baños():
    v = _valores(FIX / "plano_c11_rot270.pdf")
    assert {5.0, 1.0, 1.55, 1.65, 1.35, 1.3, 0.55, 0.7}.issubset(v)
