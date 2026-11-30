"""GET/PATCH /quotes/{id}/options: recalcula por código y conserva el despiece."""
import copy
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.calculator import calculate_quote
from tests.test_recalc_options import PIEZAS, SILESTONE


def _f(v):
    return {"valor": v, "opus": None, "sonnet": None, "status": "CONFIRMADO"}


def _card():
    def tramo(i, desc, largo, ancho, zocalos=None, frentin=None):
        return {"id": f"t{i}", "descripcion": desc, "largo_m": _f(largo), "ancho_m": _f(ancho),
                "m2": _f(round(largo * ancho, 2)), "zocalos": zocalos or [], "frentin": frentin or [], "regrueso": []}
    return {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": [
        tramo(1, "Mesada tramo 1", 3.2, 0.62),
        tramo(2, "Mesada tramo 2", 2.1, 0.62, zocalos=[
            {"lado": "trasero", "ml": 5.3, "alto_m": 0.07}, {"lado": "corrida", "ml": 3.2, "alto_m": 0.6, "tipo": "alzada"}]),
        tramo(3, "Isla", 2.4, 1.1, frentin=[{"lado": "isla", "ml": 2.4, "alto_m": 0.2}]),
    ]}]}


async def _seed(db_session, calculado=True, status=QuoteStatus.DRAFT):
    qid = str(uuid.uuid4())
    bd = {"dual_read_result": _card()}
    if calculado:
        r = calculate_quote(copy.deepcopy(SILESTONE))
        bd = {**r, "dual_read_result": _card(), "context_analysis_pending": {"x": 1}}
    db_session.add(Quote(id=qid, client_name="C", project="P", material="SILESTONE BLANCO NORTE",
                         status=status, quote_breakdown=bd))
    await db_session.commit()
    return qid


@pytest.mark.asyncio
async def test_get_devuelve_opciones_y_modelos(client, db_session):
    qid = await _seed(db_session)
    r = await client.get(f"/api/quotes/{qid}/options")
    assert r.status_code == 200
    j = r.json()
    assert j["calculated"] and j["options"]["anafe"] is True and j["options"]["tomas_qty"] == 2
    assert len(j["pileta_modelos"]) > 30 and {"sku", "name"} <= set(j["pileta_modelos"][0])


@pytest.mark.asyncio
async def test_sacar_el_anafe_recalcula_y_guarda(client, db_session):
    qid = await _seed(db_session)
    antes = calculate_quote(copy.deepcopy(SILESTONE))["total_ars"]
    r = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert r.status_code == 200, r.text
    assert r.json()["total_ars"] == antes - 43097 and r.json()["options"]["anafe"] is False
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.total_ars == antes - 43097
    assert q.quote_breakdown["dual_read_result"]["sectores"]            # el despiece sigue
    assert q.quote_breakdown["context_analysis_pending"] == {"x": 1}    # y el contexto también


@pytest.mark.asyncio
async def test_errores(client, db_session):
    qid = await _seed(db_session)
    assert (await client.patch(f"/api/quotes/{qid}/options", json={})).status_code == 422
    assert (await client.patch(f"/api/quotes/{qid}/options", json={"pileta": "banana"})).status_code == 422
    assert (await client.patch(f"/api/quotes/{qid}/options", json={"pileta": "empotrada_johnson"})).status_code == 422
    assert (await client.patch(f"/api/quotes/{qid}/options", json={"tomas_qty": -3})).status_code == 422
    assert (await client.patch("/api/quotes/nope/options", json={"anafe": True})).status_code == 404
    sin = await _seed(db_session, calculado=False)
    assert (await client.patch(f"/api/quotes/{sin}/options", json={"anafe": True})).status_code == 409


@pytest.mark.asyncio
async def test_cambiar_opciones_de_un_presupuesto_generado_lo_vuelve_a_borrador(client, db_session):
    qid = await _seed(db_session, status=QuoteStatus.VALIDATED)
    r = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert r.status_code == 200 and r.json()["status"] == "draft"
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.status == QuoteStatus.DRAFT
