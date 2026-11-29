"""Despiece de plano escaneado armado con cotas transcriptas (plano real COT-01)."""
from app.modules.quote_engine.piece_review import plan_warnings, tramo_review_reason
from app.modules.quote_engine.scanned_plan_pieces import acceptable, build_dual_result

COTAS = [0.6, 0.64, 0.42, 1.36, 0.59, 0.98]
AREAS = [1.53, 0.59, 2.12]
REAL = {"mesadas": [
    {"nombre": "Mesada 1", "con_pileta": True, "tramos": [
        {"largo": [1.36], "ancho": [0.6]}, {"largo": [0.59, 0.6], "ancho": [0.6]}]},
    {"nombre": "Mesada 2", "con_pileta": False, "tramos": [{"largo": [0.98], "ancho": [0.6]}]},
]}


def _tramos(r):
    return r["sectores"][0]["tramos"]


def test_arma_las_tres_piezas_del_plano_real():
    r = build_dual_result(REAL, COTAS)
    t = _tramos(r)
    assert [(x["largo_m"]["valor"], x["ancho_m"]["valor"]) for x in t] == [(1.36, 0.6), (1.19, 0.6), (0.98, 0.6)]
    assert t[0]["features"]["sink_simple"] and "(con pileta)" in t[0]["descripcion"]


def test_la_suma_se_marca_verificar_y_lo_directo_no():
    t = _tramos(build_dual_result(REAL, COTAS))
    assert tramo_review_reason(t[0]) is None
    assert "0.59 + 0.60" in tramo_review_reason(t[1])


def test_numero_fuera_de_las_cotas_no_pasa():
    r = build_dual_result({"mesadas": [{"nombre": "M", "tramos": [{"largo": [2.4], "ancho": [0.6]}]}]}, COTAS)
    largo = _tramos(r)[0]["largo_m"]
    assert largo["valor"] is None and largo["status"] == "DUDOSO"


def test_lista_vacia_o_demasiados_sumandos_queda_sin_medida():
    r = build_dual_result({"mesadas": [{"tramos": [{"largo": [], "ancho": [0.6, 0.6, 0.6, 0.6]}]}]}, COTAS)
    t = _tramos(r)[0]
    assert t["largo_m"]["valor"] is None and t["ancho_m"]["valor"] is None


def test_sin_piezas_devuelve_none():
    assert build_dual_result({"mesadas": []}, COTAS) is None
    assert build_dual_result({}, COTAS) is None


def test_acceptable_usa_los_m2_impresos():
    ok = build_dual_result(REAL, COTAS)
    assert acceptable(ok, AREAS) and acceptable(ok, [])
    mala = build_dual_result({"mesadas": [{"tramos": [{"largo": [0.98], "ancho": [0.6]}]}]}, COTAS)
    assert not acceptable(mala, AREAS)     # 0,59 m² contra 2,12
    assert not acceptable(None, AREAS)


def test_con_plan_areas_el_aviso_de_suma_no_salta_si_cierra():
    r = build_dual_result(REAL, COTAS)
    r["plan_areas_m2"] = AREAS
    assert not any("suman" in w for w in plan_warnings(r))
