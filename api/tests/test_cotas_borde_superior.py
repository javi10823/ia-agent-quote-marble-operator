"""Una cota que cae en el 10 % superior de la hoja no es carátula si arriba
solo hay números: el dibujo llega al borde (c11: cota de 5,00 m)."""
from pathlib import Path

import pdfplumber

from app.modules.quote_engine.cotas_extractor import extract_cotas_from_drawing

PLANO = Path(__file__).resolve().parents[2] / "bench-planos" / "c11-cocina-banos-toilette" / "plano.pdf"


def test_cota_de_5m_en_el_borde_superior_se_lee():
    with pdfplumber.open(PLANO) as pdf:
        pg = pdf.pages[0]
        cotas = extract_cotas_from_drawing(pg, table_x0=float(pg.width), dpi=200)
    valores = {round(c.value, 2) for c in cotas}
    assert 5.0 in valores
    assert {1.0, 1.55, 1.65, 1.35, 1.3}.issubset(valores)
