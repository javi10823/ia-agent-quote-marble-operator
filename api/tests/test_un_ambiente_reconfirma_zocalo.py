"""Con un solo ambiente, reconfirmar con otro zócalo no deja el viejo (QA Opus, crítico 5)."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent.router import _extract_calc_pieces_from_dual_read
from app.modules.quote_engine import context_requirements as cr
from tests.pedido_fixtures import sector, tramo


@pytest.fixture(autouse=True)
def _catalogo(monkeypatch):
    monkeypatch.setattr(cr, "_material_valido", lambda n: n == "Silestone Blanco Norte")
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: n.lower() == "rosario")


async def _seed(db_session):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="Cliente", project="Obra", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": {"sectores": [sector("s1", "cocina", "Cocina", [tramo("Mesada", 2.6, 0.6)])]}}))
    await db_session.commit()
    return qid


async def _confirmar(client, qid, zocalo):
    r = await client.post(f"/api/quotes/{qid}/context/confirm", json={
        "material": "Silestone Blanco Norte", "localidad": "Rosario", "anafe": False, "pileta": "Empotrada", "zocalo": zocalo})
    assert r.status_code == 200, r.text


async def _zocalos(db_session, qid):
    db_session.expire_all()
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    return [p for p in _extract_calc_pieces_from_dual_read(q.quote_breakdown["dual_read_result"]) if "calo" in str(p.get("description", "")).lower()
            or p.get("type") == "zocalo"], q


async def test_si_5_cm_y_despues_no_lleva_saca_el_zocalo(client, db_session):
    qid = await _seed(db_session)
    await _confirmar(client, qid, "Sí, 5 cm")
    z, _ = await _zocalos(db_session, qid)
    assert len(z) == 1
    await _confirmar(client, qid, "No lleva")
    z, q = await _zocalos(db_session, qid)
    assert z == []
    assert q.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["zocalos"] == []


async def test_si_5_cm_y_despues_10_cm_deja_un_solo_zocalo_de_10(client, db_session):
    qid = await _seed(db_session)
    await _confirmar(client, qid, "Sí, 5 cm")
    await _confirmar(client, qid, "Sí, 10 cm")
    _, q = await _zocalos(db_session, qid)
    zs = q.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["zocalos"]
    assert [z["alto_m"] for z in zs] == [0.1]
