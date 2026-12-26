"""Resumen del despiece: qué detectó, qué falta y qué preguntas quedan."""
import pytest

from app.modules.quote_engine import despiece_summary as ds


def _f(v, status="CONFIRMADO"):
    return {"valor": v, "status": status}


def _tramo(tid="t1", largo=2.0, ancho=0.6, zocalos=None, frentin=None):
    return {"id": tid, "largo_m": _f(largo), "ancho_m": _f(ancho), "zocalos": zocalos or [], "frentin": frentin or []}


def _dr(tramos, **extra):
    return {"sectores": [{"tramos": tramos, "ambiguedades": extra.pop("ambiguedades", [])}], **extra}


@pytest.fixture(autouse=True)
def _sin_config(monkeypatch):
    monkeypatch.setattr(ds.company_config, "get", lambda path, default=None: default)


def test_vacio_no_rompe():
    r = ds.build_despiece_summary(None)
    assert r["detected"]["mesadas"] == 0 and r["gaps"] == [] and r["status"]["level"] == "listo"


def test_detecta_totales():
    z = {"ml": 1.5, "alto_m": 0.05, "tipo": "zocalo", "status": "CONFIRMADO"}
    a = {"ml": 1.0, "alto_m": 0.6, "tipo": "alzada", "status": "CONFIRMADO"}
    f = {"ml": 1.59, "alto_m": 0.05}
    r = ds.build_despiece_summary(_dr([_tramo(zocalos=[z, a], frentin=[f])]))
    d = r["detected"]
    # `m2` suma todo lo que suma la tabla (mesada 1,20 + zócalo 0,08 + alzada 0,60 + faldón 0,08); `m2_mesadas`, solo la mesada
    assert (d["mesadas"], d["m2"], d["m2_mesadas"], d["zocalo_ml"], d["alzada_ml"], d["faldones"], d["faldon_ml"]) == (1, 1.96, 1.2, 1.5, 1.0, 1, 1.59)
    assert r["status"]["level"] == "listo"


def test_medida_faltante_bloquea():
    t = _tramo()
    t["ancho_m"] = _f(None, "DUDOSO")
    r = ds.build_despiece_summary(_dr([t]))
    g = r["gaps"][0]
    assert r["status"]["level"] == "bloqueado" and g["kind"] == "faltan" and g["piece_ids"] == ["t1"]


def test_zocalo_y_faldon_descartados_se_agrupan_en_una_linea():
    z = {"ml": 1.0, "alto_m": None, "tipo": "zocalo"}
    f = {"ml": None, "alto_m": 0.05}
    r = ds.build_despiece_summary(_dr([_tramo(zocalos=[z], frentin=[f])]))
    assert len(r["gaps"]) == 1 and r["gaps"][0]["piece_ids"] == ["t1-z1", "t1-f1"]
    assert r["gaps"][0]["reason"] == "2 piezas con datos que faltan"
    assert r["status"]["level"] == "bloqueado" and r["status"]["bloqueantes"] == 1


def test_alto_por_defecto_no_es_duda_se_lista_como_supuesto():
    f = {"ml": 1.59, "alto_m": 0.05, "alto_por_defecto": True}
    r = ds.build_despiece_summary(_dr([_tramo(frentin=[f])]))
    assert r["gaps"] == [] and r["status"]["level"] == "listo"
    assert any("alto" in a for a in r["assumed"])


def test_dudas_repetidas_se_agrupan_y_el_texto_tecnico_va_en_detalle():
    # Caso real: R4/R5/R3 aparecen como ambigüedad técnica Y como tramo dudoso → 3 medidas, no 7 filas.
    def dudoso(tid):
        t = _tramo(tid)
        t["largo_m"] = {"valor": 2.0, "status": "DUDOSO"}
        return t

    ambs = ["Región R4: medida dudosa (VLM eligió largo 2.31m (bucket weak, score 85))",
            "Región R5: medida dudosa (largo 2.07m inferred)"]
    r = ds.build_despiece_summary(_dr([dudoso("R4"), dudoso("R5"), dudoso("R3")], ambiguedades=ambs))
    assert len(r["gaps"]) == 1
    g = r["gaps"][0]
    assert g["reason"] == "3 medidas por confirmar" and g["piece_ids"] == ["R4", "R5", "R3"]
    assert "VLM" not in g["reason"]


def test_ambiguedad_de_anafe_se_oculta_si_el_paso_2_ya_lo_resolvio():
    amb = ["Región R3: topology detectó anafe en isla pero el brief no lo menciona"]
    assert len(ds.build_despiece_summary(_dr([_tramo("R3")], ambiguedades=amb))["gaps"]) == 1
    r = ds.build_despiece_summary(_dr([_tramo("R3")], ambiguedades=amb), {"anafe": True})
    assert r["gaps"] == []


def _op(qid, *vals):
    return {"id": qid, "label": qid, "question": "¿?", "options": [{"value": v, "label": v} for v in vals] or [{"value": "x", "label": "x"}]}


def test_las_11_preguntas_quedan_en_2_y_el_resto_se_asume():
    ids = ["material", "localidad", "anafe_count", "isla_profundidad", "isla_patas", "isla_patas_alto",
           "zocalos", "alzada", "frentin", "regrueso", "colocacion"]
    ctx = {"material": "Silestone", "localidad": "Rosario", "anafe": True}
    r = ds.build_despiece_summary(_dr([_tramo()], pending_questions=[_op(i) for i in ids]), ctx)
    assert [q["id"] for q in r["questions"]] == ["isla_profundidad"]  # patas que nadie nombró no se preguntan
    assert "sin frentín" in r["assumed"] and "sin alzada" in r["assumed"]
    assert not any("colocación" in a for a in r["assumed"])  # colocación es del Paso 2
    assert r["status"]["pendientes"] == 1


def test_las_preguntas_de_contexto_nunca_se_hacen_en_el_despiece():
    # Si falta material, localidad, anafe, colocación o pileta es un problema del Paso 2 (no deja seguir),
    # no una pregunta del Paso 3: el despiece pregunta SOLO lo que sale del plano.
    ctx_ids = ["material", "localidad", "anafe_count", "colocacion", "pileta_simple_doble"]
    r = ds.build_despiece_summary(_dr([_tramo()], pending_questions=[_op(i) for i in ctx_ids]), {"material": None, "localidad": None})
    assert r["questions"] == [] and r["status"]["level"] == "listo"


def test_isla_presence_es_del_plano_y_se_pregunta():
    r = ds.build_despiece_summary(_dr([_tramo()], pending_questions=[_op("isla_presence")]))
    assert [q["id"] for q in r["questions"]] == ["isla_presence"]


def test_tope_de_preguntas_y_oculto(monkeypatch):
    monkeypatch.setattr(ds.company_config, "get", lambda path, default=None: 2 if path == "despiece_summary.max_preguntas" else default)
    qs = [_op("isla_profundidad"), {**_op("isla_patas"), "nombrada": True}, _op("otra_cosa")]
    r = ds.build_despiece_summary(_dr([_tramo()], pending_questions=qs))
    assert len(r["questions"]) == 2 and r["questions_hidden"] == 1


def test_pregunta_ya_respondida_no_vuelve():
    dr = _dr([_tramo()], pending_questions=[_op("isla_patas")], operator_answers=[{"id": "isla_patas", "value": "x"}])
    assert ds.build_despiece_summary(dr)["questions"] == []


def test_politica_sale_de_la_config(monkeypatch):
    monkeypatch.setattr(ds.company_config, "get", lambda path, default=None: {"zocalos": {"modo": "preguntar"}} if path == "despiece_summary.preguntas" else default)
    r = ds.build_despiece_summary(_dr([_tramo()], pending_questions=[_op("zocalos")]))
    assert [q["id"] for q in r["questions"]] == ["zocalos"]


def test_nota_del_operador_se_devuelve():
    assert ds.build_despiece_summary(_dr([_tramo()], operator_notes=["isla 0,65"]))["notes"] == ["isla 0,65"]


def test_recomendada_sale_de_la_config(monkeypatch):
    monkeypatch.setattr(ds.company_config, "get", lambda path, default=None: {"isla_profundidad": "0.60"} if path == "despiece_summary.preguntas_recomendadas" else default)
    q = _op("isla_profundidad", "0.60", "0.70")
    assert ds.build_despiece_summary(_dr([_tramo()], pending_questions=[q]))["questions"][0]["recommended"] == "0.60"


def test_recomendada_fuera_de_las_opciones_se_ignora(monkeypatch):
    monkeypatch.setattr(ds.company_config, "get", lambda path, default=None: {"isla_profundidad": "9.99"} if path == "despiece_summary.preguntas_recomendadas" else default)
    q = {"id": "isla_profundidad", "options": [{"value": "0.60"}]}
    assert ds.build_despiece_summary(_dr([_tramo()], pending_questions=[q]))["questions"][0]["recommended"] is None


def test_config_real_clasifica_cada_pregunta_conocida():
    import json
    from pathlib import Path

    cfg = json.loads((Path(__file__).parent.parent / "catalog" / "config.json").read_text())["despiece_summary"]["preguntas"]
    modo = {k: v["modo"] for k, v in cfg.items()}
    assert {k for k, m in modo.items() if m == "contexto"} == {"material", "localidad", "anafe_count", "colocacion", "pileta_simple_doble"}
    assert {k for k, m in modo.items() if m == "preguntar"} == {"isla_profundidad", "isla_patas", "isla_presence"}
    assert {k: v["modo"] for k, v in ds._PREGUNTAS_RESPALDO.items()} == modo


def test_el_resumen_suma_lo_mismo_que_la_tabla_del_despiece():
    """QA Opus: el resumen sumaba solo las mesadas (3,56 m²) y la tabla también zócalos, faldones y regrueso (3,69 m²)."""
    from app.modules.agent.router import _serialize_dual_read_to_pieces

    z = {"ml": 2.0, "alto_m": 0.05, "tipo": "zocalo", "status": "CONFIRMADO"}
    f = {"ml": 1.0, "alto_m": 0.25, "quantity": 2}
    r = {"ml": 2.0, "alto_m": 0.05, "lado": "frente"}
    t = _tramo(largo=2.0, ancho=0.6, zocalos=[z], frentin=[f])
    t["regrueso"] = [r]
    t["quantity"] = 3
    dr = _dr([t, _tramo("t2", largo=1.37, ancho=0.62)])
    tabla = round(sum(round(p["width_mm"] * p["depth_mm"] / 1_000_000 + 1e-9, 2) * p["quantity"] for p in _serialize_dual_read_to_pieces(dr)), 2)
    d = ds.build_despiece_summary(dr)["detected"]
    assert d["m2"] == tabla
    assert d["m2_mesadas"] == round(1.2 * 3 + 0.85, 2)       # las mesadas solas, aparte
    assert d["m2"] > d["m2_mesadas"]
