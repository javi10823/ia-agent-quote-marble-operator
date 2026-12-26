"""Forma de pago, plazo y zona de flete por defecto salen de la config (no del código)."""
import pytest

from app.core import company_config as cc


def _cfg(monkeypatch, valores):
    monkeypatch.setattr(cc, "get", lambda p, d=None: valores.get(p, d))


def test_respaldo_es_el_valor_de_siempre(monkeypatch):
    _cfg(monkeypatch, {})
    assert (cc.forma_pago_por_defecto(), cc.plazo_por_defecto(), cc.localidad_por_defecto()) == ("Contado", "30 días", "rosario")


def test_cambiar_la_config_cambia_el_valor(monkeypatch):
    _cfg(monkeypatch, {"defaults.forma_pago": "50% anticipo", "delivery_days.default": 20, "defaults.localidad_por_defecto": " Funes "})
    assert cc.forma_pago_por_defecto() == "50% anticipo"
    assert cc.plazo_por_defecto() == "20 días"
    assert cc.localidad_por_defecto() == "funes"


def test_valores_raros_no_rompen(monkeypatch):
    _cfg(monkeypatch, {"delivery_days.default": "mucho", "defaults.forma_pago": "", "defaults.localidad_por_defecto": None})
    assert (cc.forma_pago_por_defecto(), cc.plazo_por_defecto(), cc.localidad_por_defecto()) == ("Contado", "30 días", "rosario")


def test_catalogo_real_trae_los_mismos_valores():
    import json
    from pathlib import Path

    c = json.loads((Path(__file__).parent.parent / "catalog" / "config.json").read_text())
    assert c["defaults"]["forma_pago"] == "Contado" and c["defaults"]["localidad_por_defecto"] == "rosario"
    assert c["delivery_days"]["default"] == 30


def test_calculador_sin_localidad_usa_la_zona_por_defecto_de_la_config(monkeypatch):
    from app.modules.quote_engine import calculator

    pedidas = []
    real = calculator._find_flete
    monkeypatch.setattr(calculator, "_localidad_defecto", lambda: "funes")
    monkeypatch.setattr(calculator, "_find_flete", lambda loc: pedidas.append(loc) or real("rosario"))
    r = calculator.calculate_quote({
        "client_name": "Cliente Test", "project": "Cocina", "material": "Silestone Blanco Norte",
        "pieces": [{"description": "Mesada tramo 1", "largo": 2.4, "prof": 0.6}], "colocacion": True, "plazo": "30 dias",
    })
    assert r["ok"], r
    assert pedidas[0] == "funes"  # sin localidad pide la zona configurada, no una fija en el código
