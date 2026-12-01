"""«Retiro de la mesada vieja» no puede borrar el flete (revisión Opus 01/12)."""
import pytest

from app.modules.quote_engine.skip_flete_text import should_skip_flete


@pytest.mark.parametrize("texto", [
    "Con flete a Funes; retiro en obra de la mesada vieja",
    "Incluye retiro de la mesada vieja. Flete a Funes.",
    "Obra en Funes. Con colocación y flete. Retiro en obra de lo anterior.",
    "Mesada de 2 m. Colocación incluida.",
])
def test_no_borra_el_flete(texto):
    assert should_skip_flete(texto) is False


@pytest.mark.parametrize("texto", [
    "Sin flete",
    "sacar el flete por favor",
    "Lo retiro yo en fábrica",
    "retira en fábrica",
    "Voy a buscar la mesada",
    "Con flete a Funes... mejor sin flete, lo retiro yo",
])
def test_si_lo_dice_el_operador_se_saca(texto):
    assert should_skip_flete(texto) is True
