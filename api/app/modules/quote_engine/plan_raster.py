"""DPI efectivo para rasterizar un plano sin pasar el máximo de la API de imágenes.

Anthropic rechaza imágenes con un lado de más de 8000 px (image_dimensions_too_large).
Una hoja A0/A1 (ej: 2384x1684 pt) a 300 dpi da ~9900 px y los dos lectores fallaban
("Both models failed"). El dpi se baja lo justo y se usa el MISMO valor para las
coordenadas de las cotas (extract_cotas_from_drawing(dpi=...)).
"""
from __future__ import annotations

MAX_LADO_PX = 7500  # margen bajo el límite de 8000 px


def dpi_efectivo(ancho_pt: float, alto_pt: float, dpi: int, max_lado_px: int = MAX_LADO_PX) -> int:
    """El dpi pedido, o menos si el lado más largo de la hoja superaría `max_lado_px`."""
    lado_pt = max(float(ancho_pt or 0), float(alto_pt or 0))
    if lado_pt <= 0:
        return int(dpi)
    tope = int(max_lado_px * 72 / lado_pt)
    return max(50, min(int(dpi), tope))


def dpi_para_pdf(plan_bytes: bytes, dpi: int) -> int:
    """`dpi_efectivo` leyendo el tamaño de la página 1 del PDF; si no se puede leer, el dpi pedido."""
    try:
        import io

        import pdfplumber

        with pdfplumber.open(io.BytesIO(plan_bytes)) as doc:
            pg = doc.pages[0]
            return dpi_efectivo(float(pg.width), float(pg.height), dpi)
    except Exception:
        return int(dpi)
