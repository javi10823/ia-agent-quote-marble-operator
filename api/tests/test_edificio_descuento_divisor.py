"""Regla decidida por el dueño: el descuento de edificio es PRECIO ÷ 1,18 por m² (no −18 % sobre el total).

Como los presupuestos emitidos: 019 ($260.409 / 1,18 = $220.686), 020 (floor(346 / 1,18) = 293) y 023
(floor(407 / 1,18) = 344). USD se trunca (floor), ARS se redondea. El divisor sale de
`discount.building_percentage` (18 → 1,18).
"""
import pytest

from app.core import company_config
from app.modules.quote_engine.calculator import calculate_quote


def test_el_unitario_se_divide_por_1_18_como_los_emitidos_019_020_023():
    f = company_config.precio_unitario_edificio
    assert f(260409, "ARS") == 220686          # 019: 220.685,59 → round
    assert f(346, "USD") == 293                # 020: 293,22 → floor
    assert f(407, "USD") == 344                # 023: 344,91 → floor (no 345)
    assert f(118, "USD") == 100                # justo en entero: sin error de float (118/1,18 = 99,999…)


def test_el_divisor_sale_de_la_config(monkeypatch):
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in company_config.get_config().items()}
    cfg["discount"] = {**cfg["discount"], "building_percentage": 25}
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert company_config.precio_unitario_edificio(125, "USD") == 100      # ÷ 1,25


@pytest.fixture(autouse=True)
def _paloma_a_286(monkeypatch):
    """Precio fijo del material (USD 286 s/IVA → 346 c/IVA): el test no depende del catálogo vivo."""
    from app.modules.agent.tools import catalog_tool

    real = catalog_tool._load_catalog

    def fake(name):
        items = real(name)
        if name != "materials-purastone":
            return items
        return [{**i, "price_usd": 286.0} if i.get("sku") == "PALOMA" else i for i in items]

    monkeypatch.setattr(catalog_tool, "_load_catalog", fake)


def _edificio(m2_mesada):
    return calculate_quote({
        "client_name": "WERK", "project": "Torre", "material": "PURASTONE BLANCO PALOMA - 20MM",
        "pieces": [{"description": "MB mesada", "largo": m2_mesada / 0.5, "prof": 0.5}], "localidad": "Rosario",
        "colocacion": False, "pileta": "empotrada_cliente", "plazo": "A convenir", "is_edificio": True,
    })


def test_edificio_sobre_el_umbral_baja_el_unitario_y_no_hay_descuento_sobre_el_total():
    base = _edificio(10)                      # ≤ 15 m²: sin descuento
    r = _edificio(20)                         # > 15 m²
    assert base["material_price_unit"] == 346 and not base.get("edificio_descuento")
    assert r["material_price_unit"] == 293    # floor(346 / 1,18), como el 020 emitido
    assert r["material_total"] == round(20 * 293)
    assert r["discount_pct"] == 0 and r["discount_amount"] == 0 and r["material_total_bruto"] == r["material_total"]
    assert r["edificio_descuento"] == {"pct": 18, "divisor": 1.18, "unitario_sin_descuento": 346,
                                       "unitario_con_descuento": 293}


def test_el_descuento_por_cantidad_no_se_suma_al_de_edificio():
    r = _edificio(20)                         # > 6 m² también: no debe sumarse el 5 % de cantidad
    assert r["discount_pct"] == 0


def test_un_18_explicito_en_edificio_es_el_descuento_de_edificio():
    r = calculate_quote({
        "client_name": "WERK", "project": "Torre", "material": "PURASTONE BLANCO PALOMA - 20MM",
        "pieces": [{"description": "MB mesada", "largo": 40.0, "prof": 0.5}], "localidad": "Rosario",
        "colocacion": False, "pileta": "empotrada_cliente", "plazo": "A convenir", "is_edificio": True,
        "discount_pct": 18,
    })
    assert r["material_price_unit"] == 293 and r["discount_amount"] == 0


def test_el_paso2_de_planillas_de_edificio_usa_el_mismo_descuento():
    from app.modules.quote_engine.edificio_parser import render_edificio_paso2

    resumen = {"materials": {"PURASTONE BLANCO PALOMA - 20MM": {"m2_total": 20}},
               "totals": {"m2_total": 20, "flete_qty": 0, "descuento_18_aplica": True}}
    mr = render_edificio_paso2(resumen, "Rosario")["calc_results"]["PURASTONE BLANCO PALOMA - 20MM"]
    assert mr["price_unit"] == 293 and mr["price_unit_lista"] == 346
    assert mr["material_total"] == 20 * 293 and mr["discount_amount"] == 0 and mr["material_net"] == 20 * 293
