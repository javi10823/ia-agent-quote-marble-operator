"""Regla decidida por el dueño (18/12/2026): en edificio el flete por defecto es SIEMPRE el valor de la config
(`building.fletes_por_defecto` = 4 viajes), no ceil(piezas/6). El operador puede cambiar la cantidad
(`flete_qty`); un valor explícito manda sobre el de la config.
"""
import pytest

from app.core import company_config
from app.modules.quote_engine.calculator import calculate_quote


def _edificio(piezas, **extra):
    d = {
        "client_name": "WERK", "project": "Torre", "material": "PURASTONE BLANCO PALOMA - 20MM",
        "pieces": [{"description": "MB mesada", "largo": 1.3, "prof": 0.5, "quantity": piezas}],
        "localidad": "Rosario", "colocacion": False, "pileta": "empotrada_cliente", "plazo": "A convenir",
        "is_edificio": True,
    }
    d.update(extra)
    return calculate_quote(d)


def _flete(r):
    return next(m for m in r["mo_items"] if "lete" in m["description"])


@pytest.mark.parametrize("piezas", [1, 6, 7, 48, 120])
def test_el_flete_de_edificio_es_4_sin_importar_las_piezas(piezas):
    # antes: ceil(1/6)=1, ceil(7/6)=2, ceil(48/6)=8, ceil(120/6)=20
    assert _flete(_edificio(piezas))["quantity"] == 4


def test_el_operador_puede_cambiar_la_cantidad():
    assert _flete(_edificio(48, flete_qty=5))["quantity"] == 5      # 023 emitido: 5 viajes
    assert _flete(_edificio(48, flete_qty=9))["quantity"] == 9      # y también agregar más


def test_un_particular_sigue_con_un_flete():
    r = calculate_quote({
        "client_name": "C", "project": "P", "material": "PURASTONE BLANCO PALOMA - 20MM",
        "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6}], "localidad": "Rosario",
        "colocacion": True, "pileta": "empotrada_cliente", "plazo": "A convenir",
    })
    assert _flete(r)["quantity"] == 1


def test_el_valor_sale_de_la_config(monkeypatch):
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in company_config.get_config().items()}
    assert cfg["building"]["fletes_por_defecto"] == 4 and "flete_mesadas_per_trip" not in cfg["building"]
    cfg["building"] = {**cfg["building"], "fletes_por_defecto": 3}
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert _flete(_edificio(48))["quantity"] == 3


def test_el_resumen_de_planillas_de_edificio_usa_los_mismos_viajes():
    from app.modules.quote_engine.edificio_parser import compute_edificio_aggregates

    pieza = {"id": "MB1", "material": "Blanco Paloma", "cantidad": 48, "m2_calc_total": 31.2,
             "pileta_type": None, "pileta_count": 0, "faldon_cm": None, "faldon_ml_total": 0}
    resumen = compute_edificio_aggregates({"sections": [{"type": "baño", "pieces": [pieza]}]})
    assert resumen["totals"]["pieces_physical_total"] == 48
    assert resumen["totals"]["flete_qty"] == 4          # antes ceil(48/6) = 8
