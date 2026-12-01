"""Editar un dato del cálculo o del PDF después de generar deja el presupuesto desactualizado.

Hallazgo de la revisión Opus del 01/12: cambiar la localidad en Contexto no recalculaba ni sacaba el
estado «Generado»: el flete «Funes» seguía y el PDF viejo parecía vigente.
"""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus


async def _quote(db_session, status, bd=None):
    qid = str(uuid.uuid4())
    db_session.add(Quote(
        id=qid, client_name="Estudio Prueba", project="P", material="Granito", status=status,
        total_ars=449600, total_usd=0,
        quote_breakdown=bd if bd is not None else {
            "verified_context": {"ok": True}, "localidad": "Funes", "material_name": "GRANITO",
            "mo_items": [{"description": "Flete + toma medidas Funes", "total": 75000}],
            "dual_read_result": {"sectores": []},
        },
    ))
    await db_session.commit()
    return qid


async def _reload(db_session, qid):
    db_session.expire_all()
    return (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()


@pytest.mark.asyncio
async def test_cambiar_localidad_de_un_generado_vuelve_a_borrador_y_descarta_el_calculo(client, db_session):
    qid = await _quote(db_session, QuoteStatus.VALIDATED)
    r = await client.patch(f"/api/quotes/{qid}", json={"localidad": "Rosario"})
    assert r.status_code == 200, r.text
    q = await _reload(db_session, qid)
    assert q.status == QuoteStatus.DRAFT
    assert q.total_ars is None and q.total_usd is None
    assert "mo_items" not in q.quote_breakdown and "verified_context" not in q.quote_breakdown
    assert q.quote_breakdown["localidad"] == "Rosario"          # el dato nuevo se conserva
    assert "dual_read_result" in q.quote_breakdown               # el despiece no se pierde


@pytest.mark.asyncio
async def test_cambiar_el_cliente_de_un_generado_solo_lo_vuelve_a_borrador(client, db_session):
    qid = await _quote(db_session, QuoteStatus.VALIDATED)
    r = await client.patch(f"/api/quotes/{qid}", json={"client_name": "Otro Estudio"})
    assert r.status_code == 200, r.text
    q = await _reload(db_session, qid)
    assert q.status == QuoteStatus.DRAFT
    assert q.total_ars == 449600 and "mo_items" in q.quote_breakdown   # el cálculo sigue vigente


@pytest.mark.asyncio
async def test_un_enviado_no_se_toca(client, db_session):
    qid = await _quote(db_session, QuoteStatus.SENT)
    r = await client.patch(f"/api/quotes/{qid}", json={"client_name": "Otro Estudio"})
    assert r.status_code == 200, r.text
    assert (await _reload(db_session, qid)).status == QuoteStatus.SENT


@pytest.mark.asyncio
async def test_un_borrador_sin_confirmar_no_se_resetea(client, db_session):
    qid = await _quote(db_session, QuoteStatus.DRAFT, bd={"localidad": "Funes", "dual_read_result": {}})
    r = await client.patch(f"/api/quotes/{qid}", json={"localidad": "Rosario"})
    assert r.status_code == 200, r.text
    q = await _reload(db_session, qid)
    assert q.status == QuoteStatus.DRAFT and q.total_ars == 449600
