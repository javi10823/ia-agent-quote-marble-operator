"""Un presupuesto ya validado o enviado se congela: ni el PATCH ni confirmar le tocan el cálculo (QA Opus, crítico 3)."""
import copy

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import context_requirements as cr
from tests.pedido_fixtures import guardar, pedido_de_seis
from tests.test_pedido_confirmar import RESPUESTAS, _completar, _q, _seis


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


def _foto(q):
    return copy.deepcopy({"total_ars": q.total_ars, "total_usd": q.total_usd, "project": q.project, "localidad": q.localidad,
                          "client_name": q.client_name, "status": q.status, "pileta": q.pileta, "anafe": q.anafe,
                          "bd": q.quote_breakdown})


async def _enviar(db_session, qid="qn"):
    q = await db_session.get(Quote, qid)
    q.status = QuoteStatus.SENT
    q.total_ars = 123456.0
    q.quote_breakdown = {**q.quote_breakdown, "mo_items": [{"description": "Colocación", "total": 1}],
                         "verified_context": {"localidad": "Rosario"}, "context_defaults": {"x": 1}}
    await db_session.commit()
    return _foto(await _q(db_session, qid))


async def test_cambiar_la_localidad_con_uno_enviado_da_409_y_no_toca_nada(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    antes = await _enviar(db_session)
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"localidad": "Funes"}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "presupuesto_generado"
    assert r.json()["detail"]["presupuestos"] == ["qn"]
    assert _foto(await _q(db_session, "qn")) == antes
    assert (await _q(db_session, "raiz")).localidad == "Rosario"          # y el resto tampoco: nada se escribió


async def test_cambiar_una_respuesta_del_ambiente_enviado_da_409(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    antes = await _enviar(db_session)
    r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "quincho", "respuestas": {"pileta": "Empotrada"}}]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "presupuesto_generado"
    assert _foto(await _q(db_session, "qn")) == antes


async def test_confirmar_el_resto_no_recalcula_el_enviado(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    antes = await _enviar(db_session)
    sin_quincho = [a for a in RESPUESTAS if a["clave"] != "quincho"]
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": sin_quincho})
    assert r.status_code == 200, r.text
    assert "qn" not in [x["id"] for x in r.json()["presupuestos"]]        # la pantalla no le manda [CONTEXT_CONFIRMED]
    assert _foto(await _q(db_session, "qn")) == antes
    assert (await _q(db_session, "raiz")).quote_breakdown["context_defaults"] is not None   # los demás sí se confirmaron


async def test_confirmar_con_un_cambio_que_afecta_al_enviado_da_409_y_no_guarda(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    antes = await _enviar(db_session)
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": RESPUESTAS, "datos": {"localidad": "Funes"}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "presupuesto_generado"
    assert _foto(await _q(db_session, "qn")) == antes
    assert (await _q(db_session, "raiz")).quote_breakdown.get("context_defaults") is None


async def test_datos_iguales_a_los_actuales_no_cuentan_como_cambio(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    antes = await _enviar(db_session)
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"localidad": "Rosario"}})
    assert r.status_code == 200, r.text
    assert _foto(await _q(db_session, "qn")) == antes
