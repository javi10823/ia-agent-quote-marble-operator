"""«Mesada × N»: una pileta y un anafe por cada unidad repetida (no uno por ambiente)."""
from app.modules.quote_engine.context_requirements import (
    aplicar_servicios_a_inputs, servicios_del_quote, servicios_para_calculo,
)


def _bd(*sectores):
    return {"dual_read_result": {"sectores": [
        {"id": f"s{i}", "tipo": tipo, "tramos": [{"descripcion": "x", "quantity": q} for q in qs]}
        for i, (tipo, qs) in enumerate(sectores)]}}


def test_cocina_por_12_cobra_12_piletas_y_12_anafes():
    spa = {"cocina": {"pileta": "Empotrada", "anafe": "Sí"}}
    agg = servicios_para_calculo(servicios_del_quote(spa, _bd(("cocina", [12]))))
    assert agg["pileta_qty"] == 12 and agg["anafe_qty"] == 12


def test_vanitory_por_3_cobra_3_piletas():
    spa = {"bano": {"pileta": "De apoyo"}}
    agg = servicios_para_calculo(servicios_del_quote(spa, _bd(("bano", [3]))))
    assert agg["pileta_qty"] == 3 and agg["pileta"] == "apoyo"


def test_sin_cantidad_o_en_l_sigue_siendo_una():
    spa = {"cocina": {"pileta": "Empotrada", "anafe": True}}
    agg = servicios_para_calculo(servicios_del_quote(spa, _bd(("cocina", [1, 1]))))
    assert agg["pileta_qty"] == 1 and agg["anafe_qty"] == 1


def test_no_pisa_una_cantidad_mayor_del_modelo():
    spa = {"cocina": {"pileta": "Empotrada", "anafe": True}}
    agg = servicios_para_calculo(servicios_del_quote(spa, _bd(("cocina", [2]))))
    inputs = {"pileta_qty": 5, "anafe_qty": 7}
    aplicar_servicios_a_inputs(inputs, agg, spa)
    assert inputs["pileta_qty"] == 5 and inputs["anafe_qty"] == 7
    inputs = {"pileta_qty": 1}
    aplicar_servicios_a_inputs(inputs, agg, spa)
    assert inputs["pileta_qty"] == 2 and inputs["anafe_qty"] == 2
