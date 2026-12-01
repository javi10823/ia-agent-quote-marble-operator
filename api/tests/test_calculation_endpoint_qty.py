"""Cantidades de mano de obra con coma decimal, igual que el PDF generado."""
import pytest

from app.modules.agent.router import _format_qty_ar
from app.modules.agent.tools.document_tool import _fmt_qty


@pytest.mark.parametrize("v", [9.015, 9.02, 2.4, 4.8, 6.5, 1, 2, 1.12, 0.5])
def test_cantidad_igual_que_el_pdf(v):
    assert _format_qty_ar(v) == _fmt_qty(v)
    assert "." not in _format_qty_ar(v)
