"""El vigía en el despiece: GET /pieces y las ediciones devuelven `alertas`; nunca bloquean nada."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from tests.test_despiece_confirm_empty_payload import _run


def _f(v):
    return {"valor": v, "opus": None, "sonnet": None, "status": "CONFIRMADO"}


def _card(largo=3.0):
    return {"sectores": [{"id": "s1", "tipo": "baño", "tramos": [{
        "id": "t1", "descripcion": "Vanitory", "largo_m": _f(largo), "ancho_m": _f(0.5), "m2": _f(round(largo * 0.5, 2)),
        "zocalos": [], "frentin": [], "regrueso": [],
    }]}]}


async def _seed(db_session, **cols):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Silestone Blanco Norte", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": _card()}, **cols))
    await db_session.commit()
    return qid


def _codigos(resp):
    return [(a["codigo"], a["pieza_id"]) for a in resp.json()["alertas"]]


@pytest.mark.asyncio
async def test_get_pieces_avisa_el_vanitory_de_3_m(client, db_session):
    qid = await _seed(db_session)
    r = await client.get(f"/api/quotes/{qid}/pieces")
    assert r.status_code == 200
    assert ("LARGO_PIEZA", "t1") in _codigos(r)
    assert next(a for a in r.json()["alertas"] if a["codigo"] == "LARGO_PIEZA")["texto"].startswith("Revisá: “Vanitory”")
    assert r.json()["warnings"] == [] or all("Vanitory" not in w for w in r.json()["warnings"])   # `warnings` no se toca


@pytest.mark.asyncio
async def test_la_alerta_desaparece_al_corregir_la_medida(client, db_session):
    qid = await _seed(db_session)
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1000})
    assert r.status_code == 200, r.text
    assert "LARGO_PIEZA" not in [c for c, _ in _codigos(r)]
    assert "LARGO_PIEZA" not in [c for c, _ in _codigos(await client.get(f"/api/quotes/{qid}/pieces"))]
    # y vuelve si se la deja rara de nuevo (la respuesta de la edición recalcula siempre)
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 3000})
    assert ("LARGO_PIEZA", "t1") in _codigos(r)


@pytest.mark.asyncio
async def test_edificio_no_avisa_m2_por_ambiente(client, db_session):
    qid = await _seed(db_session, is_building=True)
    assert "AMBIENTE_M2" not in [c for c, _ in _codigos(await client.get(f"/api/quotes/{qid}/pieces"))]


@pytest.mark.asyncio
async def test_el_aviso_no_bloquea_confirmar_el_despiece(db_session):
    qid = await _seed(db_session)
    await _run(db_session, qid)
    await db_session.commit()
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    vm = q.quote_breakdown.get("verified_measurements")
    assert vm and vm["sectores"][0]["tramos"][0]["largo_m"]["valor"] == 3.0   # se confirmó igual, con la medida rara
