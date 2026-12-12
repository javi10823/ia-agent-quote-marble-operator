"""Recalcular sin cambiar nada da lo mismo; cambiar una opción cambia solo lo que corresponde."""
import copy

from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.recalc_options import apply_options, current_options, rebuild_input

COMUN = {"client_name": "Estudio Prueba", "localidad": "funes", "plazo": "30 días", "colocacion": True,
         "discount_pct": 5, "is_edificio": False}
PIEZAS = [
    {"description": "Mesada tramo 1", "largo": 3.20, "prof": 0.62},
    {"description": "Mesada tramo 2", "largo": 2.10, "prof": 0.62},
    {"description": "Zócalo trasero", "largo": 5.30, "alto": 0.07},
    {"description": "Alzada corrida", "largo": 3.20, "prof": 0.60},
    {"description": "Isla", "largo": 2.40, "prof": 1.10},
    {"description": "Faldón isla", "largo": 2.40, "alto": 0.20},
]
SILESTONE = {**COMUN, "project": "Cocina", "material": "Silestone Blanco Norte 20mm", "pieces": PIEZAS,
             "pileta": "empotrada_johnson", "pileta_sku": "LUXOR171", "pileta_qty": 1,
             "anafe": True, "tomas_qty": 2, "regrueso": True, "regrueso_ml": 6.5}


def _base():
    r = calculate_quote(copy.deepcopy(SILESTONE))
    assert r.get("ok"), r
    return r


def test_sin_cambios_el_recalculo_da_exactamente_lo_mismo():
    r = _base()
    again = calculate_quote(rebuild_input(r, copy.deepcopy(PIEZAS)))
    assert again["ok"], again
    assert (again["total_ars"], again["total_usd"]) == (r["total_ars"], r["total_usd"])
    assert [(m["description"], m["quantity"], m["total"]) for m in again["mo_items"]] == \
           [(m["description"], m["quantity"], m["total"]) for m in r["mo_items"]]
    assert again["sinks"] == r["sinks"]


def test_las_opciones_actuales_se_leen_del_desglose():
    o = current_options(_base())
    assert o["anafe"] is True and o["tomas_qty"] == 2 and o["regrueso_ml"] == 6.5 and o["colocacion"] is True
    assert o["pileta"] == "empotrada_johnson" and o["pileta_qty"] == 1 and "LUXOR" in o["pileta_modelo"].upper()


def test_sacar_el_anafe_baja_solo_el_agujero_de_anafe():
    r = _base()
    data = rebuild_input(r, copy.deepcopy(PIEZAS))
    assert apply_options(data, {"anafe": False}) is None
    new = calculate_quote(data)
    quitado = [m for m in r["mo_items"] if "anafe" in m["description"].lower()][0]["total"]
    assert not any("anafe" in m["description"].lower() for m in new["mo_items"])
    assert new["total_ars"] == r["total_ars"] - quitado


def test_regrueso_a_cero_y_tomas():
    r = _base()
    d = rebuild_input(r, copy.deepcopy(PIEZAS))
    assert apply_options(d, {"regrueso_ml": 0, "tomas_qty": 4}) is None
    new = calculate_quote(d)
    assert not any("regrueso" in m["description"].lower() for m in new["mo_items"])
    assert [m for m in new["mo_items"] if "toma corriente" in m["description"].lower()][0]["quantity"] == 4


def test_cambiar_a_pileta_de_apoyo_cobra_solo_agujero():
    r = _base()
    d = rebuild_input(r, copy.deepcopy(PIEZAS))
    assert apply_options(d, {"pileta": "apoyo"}) is None
    new = calculate_quote(d)
    assert new["sinks"] == []
    assert any("apoyo" in m["description"].lower() for m in new["mo_items"])


def test_johnson_pide_modelo_y_los_valores_invalidos_se_rechazan():
    d = rebuild_input(_base(), copy.deepcopy(PIEZAS))
    assert apply_options(copy.deepcopy(d), {"pileta": "empotrada_johnson"}) == "falta_modelo_pileta"
    assert apply_options(copy.deepcopy(d), {"pileta": "banana"}) == "pileta_invalida"
    assert apply_options(copy.deepcopy(d), {"tomas_qty": -1}) == "cantidad_invalida"
    assert apply_options(copy.deepcopy(d), {"regrueso_ml": -2}) == "medida_invalida"
    assert apply_options(copy.deepcopy(d), {"pileta": "empotrada_johnson", "pileta_sku": "LUXOR171", "pileta_qty": 0}) == "cantidad_invalida"


def test_sin_pileta_saca_el_producto():
    d = rebuild_input(_base(), copy.deepcopy(PIEZAS))
    assert apply_options(d, {"pileta": None}) is None
    new = calculate_quote(d)
    assert new["ok"] and new["sinks"] == []


# ── Hueco: varios anafes y piletas de apoyo extra se perdían al recalcular ──
def _con_servicios_extra():
    data = copy.deepcopy(SILESTONE)
    data.update({"anafe": True, "anafe_qty": 2, "pileta": "empotrada_cliente", "pileta_qty": 1,
                 "pileta_apoyo_extra": 1})
    data.pop("pileta_sku", None)
    r = calculate_quote(data)
    assert r.get("ok"), r
    return r


def _lineas(r, texto):
    return [(m["description"], m["quantity"]) for m in r["mo_items"] if texto in m["description"].lower()]


def test_el_calculo_guarda_cuantos_anafes_y_apoyos_extra_cobro():
    r = _con_servicios_extra()
    assert r["anafe_qty"] == 2 and r["pileta_apoyo_extra"] == 1
    assert _lineas(r, "anafe") == [("Agujero anafe", 2)]
    assert ("Agujero pileta apoyo", 1) in _lineas(r, "apoyo")


def test_recalcular_no_pierde_el_segundo_anafe_ni_el_apoyo_extra():
    r = _con_servicios_extra()
    again = calculate_quote(rebuild_input(r, copy.deepcopy(PIEZAS)))
    assert again["ok"], again
    assert _lineas(again, "anafe") == [("Agujero anafe", 2)]
    assert _lineas(again, "apoyo") == _lineas(r, "apoyo")
    assert again["total_ars"] == r["total_ars"] and again["total_usd"] == r["total_usd"]


def test_cambiar_de_material_tambien_los_conserva():
    from app.modules.quote_engine.recalc_options import carry_service_options
    r = _con_servicios_extra()
    nuevo = {"anafe": True, "pileta": "empotrada_cliente"}
    carry_service_options(r, nuevo)
    assert nuevo["anafe_qty"] == 2 and nuevo["pileta_apoyo_extra"] == 1


def test_sin_anafe_no_queda_cantidad_fantasma():
    data = copy.deepcopy(SILESTONE)
    data["anafe"] = False
    r = calculate_quote(data)
    assert r["anafe_qty"] == 0 and current_options(r)["anafe_qty"] == 0
