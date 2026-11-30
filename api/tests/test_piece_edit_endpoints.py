"""PATCH/POST/DELETE de piezas del despiece: por código, sin modelo."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus


def _f(v):
    return {"valor": v, "opus": None, "sonnet": None, "status": "CONFIRMADO"}


def _card():
    return {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": [{
        "id": "t1", "descripcion": "Lavadero mesada", "largo_m": _f(1.6), "ancho_m": _f(0.6), "m2": _f(0.96),
        "zocalos": [{"lado": "atrás", "ml": 1.6, "alto_m": 0.1}], "frentin": [], "regrueso": [],
    }]}]}


async def _seed(db_session, breakdown=None, status=QuoteStatus.DRAFT, **cols):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito", status=status,
                         quote_breakdown=breakdown if breakdown is not None else {"dual_read_result": _card()}, **cols))
    await db_session.commit()
    return qid


@pytest.mark.asyncio
async def test_editar_el_largo_responde_la_lista_nueva_y_persiste(client, db_session):
    qid = await _seed(db_session)
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1700, "label": "Mesada lavadero"})
    assert r.status_code == 200, r.text
    p = next(x for x in r.json()["pieces"] if x["id"] == "t1")
    assert p["width_mm"] == 1700 and p["label"] == "Mesada lavadero" and p["origin"] == "EDITADO"
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["largo_m"]["valor"] == 1.7


@pytest.mark.asyncio
async def test_zocalo_editado_conserva_su_nombre_y_figura_editado(client, db_session):
    qid = await _seed(db_session)
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1-z1", json={"label": "Zócalo del fondo", "depth_mm": 80})
    assert r.status_code == 200
    z = next(x for x in r.json()["pieces"] if x["id"] == "t1-z1")
    assert z["label"] == "Zócalo del fondo" and z["depth_mm"] == 80 and z["origin"] == "EDITADO"


@pytest.mark.asyncio
async def test_agregar_y_eliminar(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/pieces", json={"type": "encimera", "label": "Isla", "width_mm": 2400, "depth_mm": 1100})
    assert r.status_code == 200 and len(r.json()["pieces"]) == 3
    r = await client.delete(f"/api/quotes/{qid}/pieces/manual_2")
    assert r.status_code == 200 and len(r.json()["pieces"]) == 2


@pytest.mark.asyncio
async def test_errores(client, db_session):
    qid = await _seed(db_session)
    assert (await client.patch(f"/api/quotes/{qid}/pieces/nope", json={"width_mm": 100})).status_code == 404
    assert (await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"type": "faldon"})).status_code == 422
    assert (await client.patch(f"/api/quotes/{qid}/pieces/t1", json={})).status_code == 422
    assert (await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": -5})).status_code == 422
    assert (await client.patch("/api/quotes/no-existe/pieces/t1", json={"width_mm": 100})).status_code == 404
    sin = await _seed(db_session, breakdown={})
    assert (await client.patch(f"/api/quotes/{sin}/pieces/t1", json={"width_mm": 100})).status_code == 409


@pytest.mark.asyncio
async def test_editar_una_pieza_de_un_presupuesto_generado_lo_vuelve_a_borrador(client, db_session):
    qid = await _seed(db_session, status=QuoteStatus.VALIDATED)
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1700})
    assert r.status_code == 200
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.status == QuoteStatus.DRAFT


@pytest.mark.asyncio
async def test_un_presupuesto_enviado_no_se_toca_de_estado(client, db_session):
    qid = await _seed(db_session, status=QuoteStatus.SENT)
    assert (await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1700})).status_code == 200
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.status == QuoteStatus.SENT
