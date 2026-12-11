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
    assert (d["mesadas"], d["m2"], d["zocalo_ml"], d["alzada_ml"], d["faldones"], d["faldon_ml"]) == (1, 1.2, 1.5, 1.0, 1, 1.59)
    assert r["status"]["level"] == "listo"


def test_medida_faltante_bloquea():
    t = _tramo()
    t["ancho_m"] = _f(None, "DUDOSO")
    r = ds.build_despiece_summary(_dr([t]))
    assert r["status"]["level"] == "bloqueado" and r["gaps"][0]["kind"] == "medida_faltante" and r["gaps"][0]["piece_id"] == "t1"


def test_zocalo_y_faldon_descartados_se_reportan():
    z = {"ml": 1.0, "alto_m": None, "tipo": "zocalo"}
    f = {"ml": None, "alto_m": 0.05}
    r = ds.build_despiece_summary(_dr([_tramo(zocalos=[z], frentin=[f])]))
    ids = {(g["kind"], g["piece_id"]) for g in r["gaps"]}
    assert ids == {("descartado", "t1-z1"), ("descartado", "t1-f1")}
    assert r["status"]["level"] == "bloqueado" and r["status"]["bloqueantes"] == 2


def test_alto_por_defecto_es_para_revisar():
    f = {"ml": 1.59, "alto_m": 0.05, "alto_por_defecto": True}
    r = ds.build_despiece_summary(_dr([_tramo(frentin=[f])]))
    assert r["gaps"][0]["kind"] == "alto_por_defecto" and r["status"]["level"] == "revisar"


def test_severidad_sale_de_la_config(monkeypatch):
    monkeypatch.setattr(
        ds.company_config, "get",
        lambda path, default=None: {"alto_por_defecto": "bloqueante"} if path == "despiece_summary.severidad" else default,
    )
    f = {"ml": 1.59, "alto_m": 0.05, "alto_por_defecto": True}
    assert ds.build_despiece_summary(_dr([_tramo(frentin=[f])]))["status"]["level"] == "bloqueado"


def test_ambiguedades_y_preguntas_con_recomendada(monkeypatch):
    monkeypatch.setattr(
        ds.company_config, "get",
        lambda path, default=None: {"isla_profundidad": "0.60"} if path == "despiece_summary.preguntas_recomendadas" else default,
    )
    q = {"id": "isla_profundidad", "label": "Profundidad", "question": "¿?", "options": [{"value": "0.60", "label": "0.60 m"}, {"value": "0.70", "label": "0.70 m"}]}
    otra = {"id": "pileta_simple_doble", "label": "Pileta", "question": "¿?", "options": [{"value": "simple", "label": "s"}]}
    r = ds.build_despiece_summary(_dr([_tramo()], ambiguedades=["El plano nombra faldón sin alto"], pending_questions=[q, otra]))
    assert [g["kind"] for g in r["gaps"]] == ["ambiguedad"]
    assert [(x["id"], x["recommended"]) for x in r["questions"]] == [("isla_profundidad", "0.60"), ("pileta_simple_doble", None)]
    assert r["status"]["preguntas"] == 2


def test_recomendada_fuera_de_las_opciones_se_ignora(monkeypatch):
    monkeypatch.setattr(
        ds.company_config, "get",
        lambda path, default=None: {"isla_profundidad": "9.99"} if path == "despiece_summary.preguntas_recomendadas" else default,
    )
    q = {"id": "isla_profundidad", "options": [{"value": "0.60"}]}
    assert ds.build_despiece_summary(_dr([_tramo()], pending_questions=[q]))["questions"][0]["recommended"] is None
