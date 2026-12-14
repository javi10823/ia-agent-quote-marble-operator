"""Marca «Revisar» del vigía en la lista de presupuestos (`quotes.vigia`): liviana, sin cargar el breakdown."""
import uuid

import pytest
from sqlalchemy import event, select

from app.models.quote import Quote, QuoteStatus
from tests.test_vigia_despiece_endpoint import _card


async def _seed(db_session, largo=3.0):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Silestone Blanco Norte", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": _card(largo)}))
    await db_session.commit()
    return qid


async def _marca(client, qid):
    r = await client.get("/api/quotes")
    assert r.status_code == 200
    return next(q for q in r.json() if q["id"] == qid)["vigia"]


@pytest.mark.asyncio
async def test_get_quotes_trae_vigia_y_no_carga_el_breakdown(client, db_session, db_engine):
    qid = await _seed(db_session)
    await client.get(f"/api/quotes/{qid}/pieces")   # el vigía se calcula al abrir el despiece
    sqls: list[str] = []
    listener = lambda conn, cur, stmt, *a: sqls.append(stmt)  # noqa: E731
    event.listen(db_engine.sync_engine, "before_cursor_execute", listener)
    try:
        marca = await _marca(client, qid)
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", listener)
    assert marca["n"] >= 1 and 1 <= len(marca["textos"]) <= 3 and marca["at"]
    sel = [s for s in sqls if "FROM quotes" in s]
    assert sel and all("quote_breakdown" not in s.split("FROM quotes")[0] for s in sel)   # diferido
    assert all("vigia" in s.split("FROM quotes")[0] for s in sel)


@pytest.mark.asyncio
async def test_la_marca_se_va_al_corregir(client, db_session):
    qid = await _seed(db_session)
    await client.get(f"/api/quotes/{qid}/pieces")
    assert (await _marca(client, qid))["n"] >= 1
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1000})
    assert r.status_code == 200, r.text
    assert (await _marca(client, qid))["n"] == 0


@pytest.mark.asyncio
async def test_sin_calcular_la_marca_es_null(client, db_session):
    qid = await _seed(db_session)
    assert await _marca(client, qid) is None


@pytest.mark.asyncio
async def test_si_guardar_la_marca_falla_la_respuesta_sigue_ok(client, db_session, monkeypatch):
    from app.modules.quote_engine import vigia

    def _boom(_a):
        raise RuntimeError("falla")
    monkeypatch.setattr(vigia, "marca_de_alertas", _boom)
    qid = await _seed(db_session)
    r = await client.get(f"/api/quotes/{qid}/pieces")
    assert r.status_code == 200 and r.json()["alertas"]
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    assert q.quote_breakdown["dual_read_result"]   # nada se rompió
