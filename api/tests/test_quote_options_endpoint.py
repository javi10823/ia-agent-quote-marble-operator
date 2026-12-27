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


async def _guardar(db_session, bd):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="SILESTONE BLANCO NORTE",
                         status=QuoteStatus.DRAFT, quote_breakdown=bd))
    await db_session.commit()
    return qid


async def _bd(db_session, qid):
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    return q.quote_breakdown


def _piezas(bd):
    return sorted((p["description"], p["largo"], p["dim2"], p["quantity"], p["m2"]) for p in bd["piece_details"])


@pytest.mark.asyncio
async def test_cambiar_una_opcion_no_pierde_la_alzada_confirmada(client, db_session):
    """La alzada derivada al confirmar no está en la lectura del plano: igual se sigue cobrando."""
    r = calculate_quote(copy.deepcopy(SILESTONE))
    lectura = _card()
    for t in lectura["sectores"][0]["tramos"]:
        t["zocalos"] = [z for z in t["zocalos"] if z.get("tipo") != "alzada"]
    qid = await _guardar(db_session, {**r, "dual_read_result": lectura, "verified_measurements": _card(),
                                  "verified_context": "confirmado"})
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert resp.status_code == 200, resp.text
    bd = await _bd(db_session, qid)
    assert _piezas(bd) == _piezas(r) and bd["material_m2"] == r["material_m2"]
    assert resp.json()["total_ars"] == r["total_ars"] - 43097
    # ida y vuelta: vuelve al total original
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": True})
    assert resp.json()["total_ars"] == r["total_ars"]
    assert _piezas(await _bd(db_session, qid)) == _piezas(r)


@pytest.mark.asyncio
async def test_con_una_medida_nueva_sin_recalcular_vale_el_despiece(client, db_session):
    r = calculate_quote({**copy.deepcopy(SILESTONE), "pieces": PIEZAS[:1]})
    qid = await _guardar(db_session, {**r, "dual_read_result": _card(), "calculo_desactualizado": True,
                                  "verified_context": "confirmado"})
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert resp.status_code == 200, resp.text
    assert len((await _bd(db_session, qid))["piece_details"]) > 1


@pytest.mark.asyncio
async def test_sin_confirmar_una_pieza_agregada_al_despiece_se_cobra(client, db_session):
    """Chatbot: calculado al crearse, sin confirmar. Agregar una pieza no rehace el cálculo: lo hace la opción."""
    r = calculate_quote({**copy.deepcopy(SILESTONE), "pieces": PIEZAS[:1]})
    qid = await _guardar(db_session, {**r, "dual_read_result": _card()})
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert resp.status_code == 200, resp.text
    assert len((await _bd(db_session, qid))["piece_details"]) > 1
