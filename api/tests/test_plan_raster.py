from pathlib import Path

from app.modules.quote_engine.plan_raster import MAX_LADO_PX, dpi_efectivo, dpi_para_pdf

C12 = Path(__file__).resolve().parents[2] / "bench-planos" / "c12-cocina-l-isla-patas" / "plano.pdf"


def test_hoja_a4_no_cambia_el_dpi():
    assert dpi_efectivo(595, 842, 300) == 300


def test_hoja_enorme_baja_el_dpi_bajo_el_limite_de_la_api():
    dpi = dpi_efectivo(2384, 1684, 300)  # a 300 dpi serían 9933 px > 8000
    assert dpi < 300 and 2384 / 72 * dpi <= MAX_LADO_PX + 1


def test_pdf_real_de_hoja_enorme():
    assert dpi_para_pdf(C12.read_bytes(), 300) < 300


def test_sin_tamaño_conserva_el_dpi():
    assert dpi_efectivo(0, 0, 300) == 300
    assert dpi_para_pdf(b"no es un pdf", 300) == 300
