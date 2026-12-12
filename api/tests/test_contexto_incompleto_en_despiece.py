"""Presupuestos viejos en el Paso 3 sin contexto completo: el listado lo informa."""
import uuid

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import context_requirements as cr


@pytest.fixture(autouse=True)
def _catalogo(monkeypatch):
    monkeypatch.setattr(cr, "_material_valido", lambda n: n == "Silestone Blanco Norte")
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: n.lower() == "rosario")


def _card():
    return {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": [{
        "id": "t1", "descripcion": "Mesada", "largo_m": {"valor": 2.0, "status": "CONFIRMADO"},
        "ancho_m": {"valor": 0.6, "status": "CONFIRMADO"}, "zocalos": [], "frentin": [], "regrueso": []}]}]}


async def _seed(db_session, **kw):
    qid = str(uuid.uuid4())
    bd = kw.pop("bd", {})
    db_session.add(Quote(id=qid, client_name="C", project="P", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": _card(), **bd}, **kw))
    await db_session.commit()
    return qid


@pytest.mark.asyncio
async def test_presupuesto_sin_contexto_avisa_que_datos_faltan(client, db_session):
    qid = await _seed(db_session)
    r = await client.get(f"/api/quotes/{qid}/pieces")
    assert r.status_code == 200, r.text
    codes = [f["code"] for f in r.json()["summary"]["contexto_incompleto"]]
    assert codes == ["falta_material", "falta_localidad", "falta_anafe", "falta_pileta", "falta_zocalo"]


@pytest.mark.asyncio
async def test_presupuesto_completo_no_avisa(client, db_session):
    qid = await _seed(db_session, material="Silestone Blanco Norte", localidad="Rosario", bd={"anafe": False, "pileta": "Empotrada", "zocalo": "No lleva"})
    r = await client.get(f"/api/quotes/{qid}/pieces")
    assert r.json()["summary"]["contexto_incompleto"] == []
