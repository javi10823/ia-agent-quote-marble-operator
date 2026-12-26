import copy

import pytest

from app.modules.quote_engine import taller_rules as tr
from app.modules.quote_engine.scanned_plan_pieces import build_dual_result

COTAS = [1.99, 0.7, 2.7, 0.6, 1.16, 1.3, 0.65, 0.07]
NOTAS = ["ZOCALO", "ALZADA"]
COCINA = {"mesadas": [{"nombre": "Cocina", "con_pileta": False, "tramos": [
    {"largo": [1.99], "ancho": [0.7]},
    {"largo": [2.7], "menos": [0.7], "ancho": [0.6]},
    {"largo": [], "menos": [0.6], "ancho": [0.6]}],
    "extras": [
        {"tipo": "zocalo", "tramo": 3, "lado": "trasero", "alto": 0.07, "largo": [1.3]},
        {"tipo": "alzada", "largo": [1.16], "alto": 0.65, "tramo": 3, "lado": "trasero"}]}]}


def _armar(monkeypatch, modo, data=COCINA, notas=NOTAS):
    monkeypatch.setattr(tr, "modo", lambda: modo)
    return build_dual_result(copy.deepcopy(data), COTAS + [1.59], [], notas)


def _tramo3(r):
    return [t for s in r["sectores"] for t in s["tramos"]][2]


def test_off_deja_todo_como_siempre(monkeypatch):
    t = _tramo3(_armar(monkeypatch, "off"))
    assert t["largo_m"]["valor"] is None


def test_sombra_no_cambia_el_resultado(monkeypatch):
    assert _armar(monkeypatch, "shadow") == _armar(monkeypatch, "off")


def test_enforce_arma_la_pata_sumando_zocalo_y_alzada_y_resta_el_zocalo(monkeypatch):
    t = _tramo3(_armar(monkeypatch, "enforce"))
    assert t["largo_m"]["valor"] == pytest.approx(2.46)
    zoc = [z for z in t["zocalos"] if z["tipo"] == "zocalo"]
    alz = [z for z in t["zocalos"] if z["tipo"] == "alzada"]
    assert len(zoc) == 1 and zoc[0]["ml"] == pytest.approx(1.30)
    assert alz[0]["ml"] == pytest.approx(1.16)


def test_sin_alzada_el_largo_sigue_en_blanco(monkeypatch):
    data = copy.deepcopy(COCINA)
    data["mesadas"][0]["extras"] = [data["mesadas"][0]["extras"][0]]
    assert _tramo3(_armar(monkeypatch, "enforce", data))["largo_m"]["valor"] is None


def test_alzada_que_cubre_todo_el_lado_saca_el_zocalo(monkeypatch):
    data = {"mesadas": [{"nombre": "M", "con_pileta": False, "tramos": [{"largo": [1.16], "ancho": [0.6]}],
                         "extras": [{"tipo": "zocalo", "tramo": 1, "lado": "trasero", "alto": 0.07},
                                    {"tipo": "alzada", "largo": [1.16], "alto": 0.65, "tramo": 1, "lado": "trasero"}]}]}
    r = _armar(monkeypatch, "enforce", data)
    t = r["sectores"][0]["tramos"][0]
    assert [z["tipo"] for z in t["zocalos"]] == ["alzada"]
    r0 = _armar(monkeypatch, "off", data)
    assert [z["tipo"] for z in r0["sectores"][0]["tramos"][0]["zocalos"]] == ["zocalo", "alzada"]


def test_modo_invalido_o_sin_config_es_off(monkeypatch):
    import app.modules.agent.tools.catalog_tool as ct
    monkeypatch.setattr(ct, "get_ai_config", lambda: {"taller_rules_mode": "cualquier-cosa"})
    assert tr.modo() == "off"
    monkeypatch.setattr(ct, "get_ai_config", lambda: {})
    assert tr.modo() == "off"


FALDON = {"mesadas": [{"nombre": "Baño", "con_pileta": False, "tramos": [{"largo": [1.6], "ancho": [0.59]}],
                       "extras": [{"tipo": "faldon", "largo": [1.59], "alto": None, "tramo": 1, "lado": "frente"}]}]}

NOTAS_F = ["Faldón frente"]


def _faldones(r):
    return [f for s in r["sectores"] for t in s["tramos"] for f in t["frentin"]]


def test_faldon_sin_alto_usa_el_parametro_solo_en_enforce(monkeypatch):
    import app.core.company_config as cc
    monkeypatch.setattr(cc, "get", lambda path, default=None: 0.05 if path == "measurements.default_faldon_height" else default)
    assert _faldones(_armar(monkeypatch, "off", FALDON, NOTAS_F)) == []
    assert _faldones(_armar(monkeypatch, "shadow", FALDON, NOTAS_F)) == []
    f = _faldones(_armar(monkeypatch, "enforce", FALDON, NOTAS_F))
    assert len(f) == 1 and f[0]["alto_m"] == 0.05 and f[0]["ml"] == pytest.approx(1.59)
    assert f[0]["status"] == "UNANCHORED" and "faldón" in f[0]["unanchored_reason"]


def test_el_alto_del_faldon_sale_de_la_config(monkeypatch):
    import app.core.company_config as cc
    monkeypatch.setattr(cc, "get", lambda path, default=None: 0.04 if path == "measurements.default_faldon_height" else default)
    assert _faldones(_armar(monkeypatch, "enforce", FALDON, NOTAS_F))[0]["alto_m"] == 0.04
