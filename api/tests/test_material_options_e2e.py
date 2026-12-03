"""Enganche real en calculate_quote: plano con 3 opciones => presupuestos independientes (catálogo real)."""
import uuid

import pytest
from sqlalchemy import select, update as sql_update

from app.models.quote import Quote, QuoteStatus
from app.modules.agent.agent import AgentService

NOTAS = ["COTIZAR EN: opción 1: SILESTONE BLANCO NORTE, opción 2: GRANITO GRIS MARA, opción 3: TRAVERTINO XYZ"]


def _inputs(material):
    return {
        "client_name": "Cliente Prueba", "project": "Cocina", "material": material,
        "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6}],
        "localidad": "rosario", "plazo": "30 días",
    }


async def _base(db):
    qid = f"e2e-{uuid.uuid4()}"
    db.add(Quote(id=qid, client_name="Cliente Prueba", project="Cocina", material="Silestone Blanco Norte",
                 localidad="rosario", messages=[], status=QuoteStatus.DRAFT))
    await db.commit()
    await db.execute(sql_update(Quote).where(Quote.id == qid).values(
        quote_breakdown={"dual_read_result": {"notas_del_plano": NOTAS}}))
    await db.commit()
    return qid


@pytest.mark.asyncio
async def test_calculate_quote_crea_las_opciones_una_sola_vez(db_session):
    qid = await _base(db_session)
    svc = AgentService()
    res = await svc._execute_tool("calculate_quote", _inputs("Silestone Blanco Norte"), quote_id=qid, db=db_session)
    assert res["ok"] is True, res.get("error")
    grupo = (await db_session.execute(select(Quote).where(Quote.comparison_group_id == qid))).scalars().all()
    mats = sorted((q.material or "").upper() for q in grupo)
    assert len(grupo) >= 2 and all(q.parent_quote_id is None for q in grupo)
    assert all(q.total_ars for q in grupo if q.id != qid)
    # recalcular la base no duplica
    await svc._execute_tool("calculate_quote", _inputs("Silestone Blanco Norte"), quote_id=qid, db=db_session)
    grupo2 = (await db_session.execute(select(Quote).where(Quote.comparison_group_id == qid))).scalars().all()
    assert len(grupo2) == len(grupo)
