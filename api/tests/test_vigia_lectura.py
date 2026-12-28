"""M² de menos y conflictos de lectura sin resolver piden confirmación antes de emitir."""
import copy

from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision
from app.modules.quote_engine.vigia import alertas_lectura, anomalias_para_emitir


def _f(v, status="CONFIRMADO", **kw):
    return {"valor": v, "status": status, "opus": None, "sonnet": None, **kw}


def _bd(planilla=None, **tramo):
    t = {"id": "t1", "descripcion": "Mesada", "largo_m": _f(2.0), "ancho_m": _f(0.6), "m2": _f(1.2),
         "zocalos": [{"lado": "trasero", "ml": 2.0, "alto_m": 0.05, "status": "CONFIRMADO"}], **tramo}
    return {"dual_read_result": {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": [t]}]},
            "dual_read_planilla_m2": planilla}


def _codigos(bd):
    return [a["codigo"] for a in alertas_lectura(bd)]


def test_m2_de_menos_pide_confirmacion_y_de_mas_o_igual_no():
    assert _codigos(_bd(1.80)) == ["M2_FALTAN"]
    assert _codigos(_bd(1.30)) == [] and _codigos(_bd(1.00)) == [] and _codigos(_bd(None)) == []
    assert _codigos(_bd(2.50, quantity=2)) == []


def test_m2_no_aplica_repartido_ni_en_obras_ni_enviado():
    for extra in ({"reparto_plano": {"material": "x"}}, {"is_edificio": True}, {"_enviado": True}):
        assert _codigos({**_bd(5.0), **extra}) == []
    otros = _bd(5.0)
    otros["dual_read_result"]["otros_presupuestos"] = [{"id": "x"}]
    assert _codigos(otros) == []


def test_conflicto_sin_valor_avisa_que_no_se_cobra_y_editado_no():
    bd = _bd(largo_m=_f(None, "CONFLICTO", opus=2.0, sonnet=2.4))
    [a] = alertas_lectura(bd)
    assert a["codigo"] == "LECTURA_CONFLICTO" and "2,40" in a["texto"] and "no se cobra" in a["texto"]
    assert _codigos(_bd(largo_m=_f(2.0))) == []
    zocalo = [{"lado": "trasero", "ml": 2.0, "alto_m": 0.05, "status": "CONFLICTO", "opus_ml": 2.0, "sonnet_ml": 2.4}]
    assert _codigos(_bd(zocalos=zocalo)) == ["LECTURA_CONFLICTO"]
    assert _codigos(_bd(zocalos=[{**zocalo[0], "ml": 0}])) == []


def test_frena_la_emision_hasta_confirmar():
    bd = _bd(1.80)
    [a] = anomalias_para_emitir(bd)
    assert any("el plano dice 1,80" in e for e in errores_que_bloquean_emision(copy.deepcopy(bd)))
    assert anomalias_para_emitir({**bd, "anomalias_confirmadas": [a["clave"]]}) == []
    assert not any("el plano dice" in e for e in errores_que_bloquean_emision(copy.deepcopy(bd), enviado=True))


def test_manda_lo_confirmado_sobre_la_lectura():
    bd = _bd(1.30)
    bd["verified_measurements"] = _bd()["dual_read_result"]
    bd["dual_read_result"]["sectores"][0]["tramos"][0]["m2"] = _f(0.5)
    assert _codigos(bd) == []


def test_m2_en_un_plano_comun_con_ambiente_avisa():
    """Todo presupuesto leído de un plano lleva `ambiente`: no quiere decir que esté repartido."""
    assert _codigos({**_bd(5.0), "ambiente": {"clave": "cocina", "etiqueta": "Cocina"}}) == ["M2_FALTAN"]


def test_no_falta_lo_que_el_operador_saco_ni_lo_que_ya_viene_por_cantidad():
    bd = _bd(1.30)
    tramo = bd["dual_read_result"]["sectores"][0]["tramos"][0]
    tramo["zocalos_guardados"], tramo["zocalos"] = tramo["zocalos"], []
    assert _codigos(bd) == []
    assert _codigos(_bd(2.40, quantity=2, m2=_f(2.4), zocalos=[])) == []
    assert _codigos(_bd(3.60, quantity=2, m2=_f(2.4), zocalos=[])) == ["M2_FALTAN"]
