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


def test_las_frases_editadas_en_configuracion_mandan(monkeypatch):
    from app.core import company_config
    cfg = {"flete_frases": {"sin_flete": ["  Sin Acarreo "], "retira_cliente": ["paso a buscarla"]}}
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)
    assert should_skip_flete("Va sin acarreo") is True            # la frase nueva (en minúscula) vale
    assert should_skip_flete("paso a buscarla el lunes") is True
    assert should_skip_flete("sin flete") is False                # la vieja ya no está en la lista editada
    assert should_skip_flete("paso a buscarla, con flete a Funes") is False   # pedir flete sigue ganando


def test_si_la_config_esta_rota_se_usan_las_frases_de_siempre(monkeypatch):
    from app.core import company_config
    for malo in ({}, {"flete_frases": {"sin_flete": []}}, {"flete_frases": {"sin_flete": "texto"}}, {"flete_frases": {"sin_flete": [3, ""]}}):
        monkeypatch.setattr(company_config, "get_config", lambda m=malo: m)
        assert should_skip_flete("sin flete") is True
        assert should_skip_flete("Con flete a Funes; retiro en obra de la mesada vieja") is False
