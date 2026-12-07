"""Funciones puras de scripts/bench_agente.py (sin red ni base)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def ba():
    # El script fuerza DATABASE_URL/OUTPUT_DIR al importarse: se restauran para no afectar otros tests.
    import os
    guardado = dict(os.environ)
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location("bench_agente", _SCRIPTS / "bench_agente.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    os.environ.clear()
    os.environ.update(guardado)
    return mod


def test_fuerza_sqlite_al_importar(ba):
    # El aislamiento se hace al importar, antes que la app lea settings.
    src = (_SCRIPTS / "bench_agente.py").read_text()
    assert 'os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"' in src.split("import argparse")[0]


def test_costo_por_familia(ba):
    assert ba.costo_usd("claude-opus-4-6", 1_000_000, 0, 0, 0) == pytest.approx(5.0)
    assert ba.costo_usd("claude-sonnet-4-6", 0, 1_000_000, 0, 0) == pytest.approx(15.0)
    assert ba.costo_usd("claude-opus-4-6", 0, 0, 1_000_000, 1_000_000) == pytest.approx(0.5 + 6.25)
    assert ba.costo_usd("claude-sonnet-4-6", 0, 0, 1_000_000, 1_000_000) == pytest.approx(0.3 + 3.75)


def test_metricas_separan_mesadas_zocalos_y_faldones(ba):
    m = ba.metricas_de_inputs({"pieces": [
        {"description": "Mesada 1", "largo": 1.8, "prof": 0.65},
        {"description": "Zócalo trasero", "largo": 1.8, "alto": 0.07},
        {"description": "Frentín", "largo": 1.0, "alto": 0.05},
        {"description": "Mesada isla", "largo": 1.0, "prof": 0.6, "quantity": 2},
        {"description": "Mesada sin ancho", "largo": 0.5},
    ]})
    assert m["m2_mesadas"] == pytest.approx(1.8 * 0.65 + 2 * 0.6, abs=0.01)
    assert m["zocalo_ml"] == pytest.approx(1.8)
    assert m["faldones"] == 1
    assert m["tramos_en_blanco"] == 1
    assert {"l": 1.0, "a": 0.6, "cant": 2} in m["piezas_det"]


def test_mesada_con_zocalo_en_la_descripcion_es_mesada(ba):
    m = ba.metricas_de_inputs({"pieces": [{"description": "Mesada con zócalo", "largo": 1.0, "prof": 0.6}]})
    assert m["m2_mesadas"] == pytest.approx(0.6) and m["zocalo_ml"] == 0


def test_pileta_qty_y_campos(ba):
    assert ba.pileta_qty({"pileta_modelos": [{"sku": "A", "quantity": 1}, {"sku": "B", "quantity": 1}]}) == 2
    assert ba.pileta_qty({"pileta": "empotrada_cliente", "pileta_qty": 2}) == 2
    assert ba.pileta_qty({"pileta": "apoyo"}) == 1
    assert ba.pileta_qty({}) == 0
    c = ba.campos_de_inputs({"material": "X", "localidad": "Rosario", "colocacion": True, "anafe": True, "anafe_qty": 0})
    assert c["anafe"] is False and c["colocacion"] is True and c["pileta_qty"] == 0


def test_puntuar_campos_material_sin_espacios_ni_acentos(ba):
    exp = {"material": "Purastone Blanco Cana", "localidad": "Rosario", "anafe": False, "pileta_qty": 2}
    got = {"material": "PURA STONE BLANCO CANA", "localidad": "rosario", "anafe": False, "pileta_qty": 2}
    assert all(ba.puntuar_campos(got, exp).values())
    got["material"] = "Purastone Blanco Paloma"
    got["anafe"] = True
    r = ba.puntuar_campos(got, exp)
    assert r["material"] is False and r["anafe"] is False and r["pileta_qty"] is True


def _esperado():
    return {"m2_mesadas": 0.79, "tramos_en_blanco": 0, "zocalo_ml": 0.0, "faldones": 0,
            "piezas": [{"l": 1.0, "a": 0.4, "cant": 1}, {"l": 0.65, "a": 0.6, "cant": 1}],
            "servicios": [{"servicio": "colocacion", "cantidad": 1}, {"servicio": "flete", "cantidad": 1}],
            "servicios_no_cobrados": ["pileta"],
            "inputs_calculo": {"material": "Gris Mara", "localidad": "Rosario", "colocacion": True,
                               "pileta_qty": 0, "anafe": False}}


def _corrida(**kw):
    base = {"inputs": {"material": "GRANITO GRIS MARA", "localidad": "Rosario", "colocacion": True,
                       "pieces": [{"description": "Mesada 1", "largo": 1.0, "prof": 0.4},
                                  {"description": "Mesada 2", "largo": 0.65, "prof": 0.6}]},
            "mo_items": [{"description": "Colocación", "quantity": 1}, {"description": "Flete + toma medidas Rosario", "quantity": 1}],
            "vueltas": [{"modelo": "claude-opus-4-6", "ent": 1, "sal": 1, "cl": 0, "cw": 0, "usd": 0.4, "i": 0},
                        {"modelo": "claude-sonnet-4-6", "ent": 1, "sal": 1, "cl": 0, "cw": 0, "usd": 0.1, "i": 1}],
            "turnos": 1}
    base.update(kw)
    return base


def test_puntuar_corrida_perfecta(ba):
    r = ba.puntuar(_corrida(), _esperado())
    assert r["caso"] == pytest.approx(1.0)
    assert all(r["campos"].values())


def test_puntuar_sin_calculo_vale_cero(ba):
    r = ba.puntuar(_corrida(inputs=None, error="el agente no llamó a calculate_quote"), _esperado())
    assert r["caso"] == 0 and not any(r["campos"].values())


def test_servicio_de_mas_baja_el_puntaje(ba):
    mo = _corrida()["mo_items"] + [{"description": "Agujero y pegado pileta", "quantity": 1}]
    r = ba.puntuar(_corrida(mo_items=mo), _esperado())
    assert r["servicios"] == pytest.approx(2 / 4)  # 2 bien / (2 esperados + 2 por uno prohibido)


def test_agregar_y_comparar_detecta_regresion_de_campo(ba):
    e = _esperado()
    ca = [_corrida() for _ in range(5)]
    cb = [_corrida() for _ in range(4)] + [_corrida(inputs={**_corrida()["inputs"], "anafe": True})]
    a = {"c05": ba.agregar([ba.puntuar(c, e) for c in ca], ca)}
    b = {"c05": ba.agregar([ba.puntuar(c, e) for c in cb], cb)}
    assert a["c05"]["usd_turno"] == pytest.approx(0.5)
    assert a["c05"]["usd_vuelta0"] == pytest.approx(0.4)
    assert a["c05"]["modelo_vuelta0"] == ["opus"]
    regr = ba.comparar(a, b)
    assert any("campo anafe 100 % → 80 %" in x for x in regr)
    assert ba.comparar(a, a) == []


def test_turnos_del_caso_con_y_sin_respuesta(ba, tmp_path):
    assert ba.turnos_del_caso(tmp_path) == [ba.TURNO_CONFIRMAR, ba.TURNO_PASO2, ba.TURNO_SEGUIR]
    (tmp_path / "agente").mkdir()
    (tmp_path / "agente" / "operador.json").write_text('{"respuesta": "Sin anafe."}')
    assert ba.turnos_del_caso(tmp_path) == [ba.TURNO_CONFIRMAR, ba.TURNO_PASO2, "Sin anafe.", ba.TURNO_SEGUIR]


def test_corregir_despiece_deja_las_piezas_del_taller(ba):
    dual = {"sectores": [{"id": "s", "tipo": "cocina", "tramos": [
        {"id": "t1", "descripcion": "x", "largo_m": {"valor": 0.92, "status": "DUDOSO"},
         "ancho_m": {"valor": 0.4}, "zocalos": [{"ml": 1}]}]}, {"id": "s2", "tramos": [{"id": "z"}]}]}
    ba.corregir_despiece(dual, [{"l": 1.0, "a": 0.4, "cant": 1}, {"l": 0.65, "a": 0.6, "cant": 2}])
    tramos = dual["sectores"][0]["tramos"]
    assert [(t["largo_m"]["valor"], t["ancho_m"]["valor"]) for t in tramos] == [(1.0, 0.4), (0.65, 0.6), (0.65, 0.6)]
    assert all(t["zocalos"] == [] for t in tramos) and dual["sectores"][1]["tramos"] == []


# ── Selección de modelo del loop (agent._usar_opus) ──────────────────────────────────────

@pytest.mark.parametrize("vision,vuelta,visual,conf,cfg,esperado", [
    (True, 0, False, False, {}, True),                                       # plano nuevo: Opus
    (True, 0, False, True, {}, True),                                        # default: igual que antes
    (True, 0, False, True, {"use_opus_after_despiece": True}, True),
    (True, 0, False, True, {"use_opus_after_despiece": False}, False),       # variante B
    (True, 0, False, False, {"use_opus_after_despiece": False}, True),       # sin despiece confirmado: Opus
    (True, 2, True, True, {"use_opus_after_despiece": False}, True),         # después de read_plan: Opus
    (True, 1, False, True, {}, False),                                       # vueltas siguientes: agente
    (False, 0, False, True, {}, False),                                      # sin dibujo: agente
    (True, 0, False, False, {"use_opus_for_plans": False}, False),
])
def test_usar_opus(vision, vuelta, visual, conf, cfg, esperado):
    from app.modules.agent.agent import _usar_opus
    assert _usar_opus(vision, vuelta, visual, conf, cfg) is esperado


def test_puntua_lo_que_recibio_el_calculador_y_aparte_lo_del_modelo(ba):
    # guardrail-A repuso una pieza que el modelo no mandó: lo cobrado es lo del calculador.
    crudo = {"material": "GRIS MARA", "localidad": "Rosario", "colocacion": True,
             "pieces": [{"description": "Mesada 1", "largo": 1.0, "prof": 0.4}]}
    calc = {**crudo, "pieces": crudo["pieces"] + [{"description": "Mesada 2", "largo": 0.65, "prof": 0.6}]}
    r = ba.puntuar(_corrida(inputs=crudo, inputs_calc=calc), _esperado())
    assert r["lectura"] == pytest.approx(1.0)
    assert r["lectura_modelo"] < 1.0
