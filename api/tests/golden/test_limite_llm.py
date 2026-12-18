"""Robustez del límite del modelo (R1–R7): lo que el modelo contesta mal NUNCA termina en un importe falso.

Brief mínimo: UNA cocina en granito gris mara, en Rosario. El esperado es siempre el mismo: o el operador ve «falta la
medida» / una aclaración y NO hay importe, o el importe sale del despiece confirmado (no de lo que escribió el modelo)."""
import pytest

from tests.golden import flujo as F
from tests.golden.procedencia import piezas_guardadas
from tests.pedido_fixtures import releer

BRIEF = "Cliente: Cliente Prueba\ncocina 2,60 x 0,60 en granito gris mara, en rosario"
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}}]


async def _sin_importe(db_engine, qid):
    q = await releer(db_engine, qid)
    assert not q.total_ars and not q.total_usd and "total_ars" not in (q.quote_breakdown or {})


async def _leer_roto(client, golden, monkeypatch, db_engine, cassette):
    c = golden(cassette)
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, BRIEF)
    ped = await F.pedido(client, raiz)
    qid = F.letras(ped)["A"]
    assert piezas_guardadas(await F.bd_de(db_engine, qid)) == []        # ninguna medida guardada
    pieza = ped["ambientes"][0]["piezas"]
    assert pieza and all(p["falta_medida"] for p in pieza), pieza        # «falta la medida»
    r = await F.confirmar_paso2(client, raiz, PASO2, {"cliente": "Cliente Prueba"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pedido_incompleto"
    assert "falta_medida" in {f["code"] for f in r.json()["detail"]["faltantes"]}
    await _sin_importe(db_engine, qid)
    assert not [e for e in c.entradas.values() if e["operacion"] == "agent.stream_chat"]   # ninguna vuelta del agente
    return c


async def test_r1_lectura_con_json_roto_reintenta_tres_veces_y_pide_la_medida(client, golden, mundo, monkeypatch, db_engine):
    c = await _leer_roto(client, golden, monkeypatch, db_engine, "r1")
    assert sum(e["veces"] for e in c.entradas.values() if e["operacion"] == "text_parser._parse_measurements_una_vez") == 3


async def test_r2_largo_como_texto_no_es_una_medida(client, golden, mundo, monkeypatch, db_engine):
    await _leer_roto(client, golden, monkeypatch, db_engine, "r2")


async def test_r3_respuesta_sin_pieces_pide_la_medida(client, golden, mundo, monkeypatch, db_engine):
    await _leer_roto(client, golden, monkeypatch, db_engine, "r3")
