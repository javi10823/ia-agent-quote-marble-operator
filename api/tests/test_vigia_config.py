"""Lectores de las reglas del vigía (`vigia.*`): valores de siempre y respaldo ante un valor inválido."""
import pytest

from app.core import company_config as cc


@pytest.fixture
def cfg(monkeypatch):
    def poner(valor):
        monkeypatch.setattr(cc, "get_config", lambda: valor)
    return poner


def test_valores_por_defecto_de_la_config_del_archivo():
    assert cc.vigia_activo() is True
    assert cc.rango_ambiente("cocina") == (1.5, 8.0, 5.5)
    assert cc.rango_ambiente("bano") == (0.2, 2.5, 2.2)
    assert cc.rango_ambiente("isla") == (0.8, 4.0, 3.5)
    assert cc.rango_ambiente("edificio") is None
    assert cc.prof_rango() == (0.20, 1.40)
    assert "alzada" in cc.palabras_sin_control_profundidad() and "zócalo" in cc.palabras_sin_control_profundidad()
    assert cc.placa_natural() == (2.90, 1.70)
    assert cc.tolerancia_precio_pct() == 15.0


def test_sin_la_clave_vigia_valen_los_de_siempre(cfg):
    cfg({})
    assert cc.rango_ambiente("quincho") == (0.5, 6.0, 4.5)
    assert cc.prof_rango() == (0.20, 1.40) and cc.placa_natural() == (2.90, 1.70) and cc.vigia_activo() is True


def test_valores_invalidos_en_la_base_devuelven_el_respaldo(cfg):
    cfg({"vigia": {"activo": "si", "profundidad_min": "x", "profundidad_max": -3, "placa_natural_largo": None,
                   "tolerancia_precio_pct": 500, "sin_control_profundidad": [],
                   "ambientes": {"cocina": {"m2_min": 9, "m2_max": 2, "largo_max": "ancho"}}}})
    assert cc.vigia_activo() is True
    assert cc.prof_rango() == (0.20, 1.40)
    assert cc.placa_natural() == (2.90, 1.70)
    assert cc.tolerancia_precio_pct() == 15.0
    assert cc.rango_ambiente("cocina") == (1.5, 8.0, 5.5)
    assert "pata" in cc.palabras_sin_control_profundidad()


def test_valores_editados_se_respetan(cfg):
    cfg({"vigia": {"activo": False, "profundidad_max": 2.0, "ambientes": {"cocina": {"m2_min": 2, "m2_max": 12, "largo_max": 6}}}})
    assert cc.vigia_activo() is False
    assert cc.prof_rango() == (0.20, 2.0)
    assert cc.rango_ambiente("cocina") == (2.0, 12.0, 6.0)
