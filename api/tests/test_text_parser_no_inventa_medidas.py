"""El parser de texto no le manda al modelo un texto sin medidas: el vanitory del brief de «Javi test»
(«vanitory en dos opciones de mármol barato») volvía como un vanitory de 0,60 × 0,50 inventado."""
from unittest.mock import patch

import pytest

from app.modules.quote_engine import text_parser
from app.modules.quote_engine.text_parser import parse_brief_to_card, texto_trae_medidas


@pytest.mark.parametrize("texto", [
    "vanitory en dos opciones de marmol barato. con colocacion en rosario",
    "Vanitory\nMarmol barato",
    "baño de visitas, 2 opciones, plazo 30 días",
    "",
])
def test_texto_sin_medidas_no_trae_medidas(texto):
    assert texto_trae_medidas(texto) is False


@pytest.mark.parametrize("texto", [
    "mesada de cocina de 2,60 x 0,60",
    "isla en 2 x 1 metro",
    "vanitory de 80 cm",
    "mesada 1.20×0.60",
    "barra de 3 mts",
])
def test_texto_con_medidas_las_trae(texto):
    assert texto_trae_medidas(texto) is True


@pytest.mark.asyncio
async def test_sin_medidas_no_se_llama_al_modelo_y_no_hay_piezas():
    with patch.object(text_parser, "_parse_measurements_una_vez", side_effect=AssertionError("no debía llamar al modelo")) as m:
        res = await parse_brief_to_card("vanitory en dos opciones de marmol barato. con colocacion en rosario", "Marmol barato")
    assert res is None
    m.assert_not_called()


@pytest.mark.asyncio
async def test_con_medidas_si_se_llama_al_modelo():
    falso = {"pieces": [{"description": "Mesada", "largo": 2.6, "prof": 0.6}]}
    with patch.object(text_parser, "_parse_measurements_una_vez", return_value=falso) as m:
        res = await parse_brief_to_card("mesada de cocina de 2,60 x 0,60", "Silestone")
    assert res is not None
    m.assert_called_once()
