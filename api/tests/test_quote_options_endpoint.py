"""GET/PATCH /quotes/{id}/options: recalcula por código y conserva el despiece."""
import copy
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent.router import _extract_calc_pieces_from_dual_read
from app.modules.quote_engine.dual_reader import merge_alzada_tramos_into_dual_read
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


def _lectura_y_confirmado():
    """La lectura sin alzada y lo confirmado con la alzada armada al confirmar (tramo derivado)."""
    lectura = _card()
    for t in lectura["sectores"][0]["tramos"]:
        t["zocalos"] = [z for z in t["zocalos"] if z.get("tipo") != "alzada"]
    confirmado = merge_alzada_tramos_into_dual_read(lectura, alto_m=0.6, active=True)
    calculo = calculate_quote({**copy.deepcopy(SILESTONE), "pieces": _extract_calc_pieces_from_dual_read(confirmado)})
    assert any(p["description"].lower().startswith("alzada") for p in calculo["piece_details"])
    return lectura, confirmado, calculo


@pytest.mark.asyncio
@pytest.mark.parametrize("desactualizado", [False, True])
async def test_cambiar_una_opcion_no_pierde_la_alzada_confirmada(client, db_session, desactualizado):
    lectura, confirmado, r = _lectura_y_confirmado()
    qid = await _guardar(db_session, {**r, "dual_read_result": lectura, "verified_measurements": confirmado,
                                      "calculo_desactualizado": desactualizado})
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert resp.status_code == 200, resp.text
    bd = await _bd(db_session, qid)
    assert _piezas(bd) == _piezas(r) and bd["material_m2"] == r["material_m2"]
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": True})   # ida y vuelta
    assert resp.json()["total_ars"] == r["total_ars"]
    assert _piezas(await _bd(db_session, qid)) == _piezas(r)


@pytest.mark.asyncio
async def test_lo_cambiado_en_el_despiece_despues_de_calcular_se_respeta(client, db_session):
    """Zócalo más alto desde Contexto y pieza agregada: manda el despiece; la alzada sigue una sola vez."""
    lectura, confirmado, r = _lectura_y_confirmado()
    lectura["sectores"][0]["tramos"][1]["zocalos"][0]["alto_m"] = 0.10
    nueva = copy.deepcopy(lectura["sectores"][0]["tramos"][0])
    nueva.update(id="t9", descripcion="Mesada nueva", largo_m=_f(1.0), m2=_f(0.62))
    lectura["sectores"][0]["tramos"].append(nueva)
    qid = await _guardar(db_session, {**r, "dual_read_result": lectura, "verified_measurements": confirmado})
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert resp.status_code == 200, resp.text
    piezas = _piezas(await _bd(db_session, qid))
    assert any(p[0].startswith("Zócalo") and p[2] == 0.10 for p in piezas)
    assert not any(p[0].startswith("Zócalo") and p[2] == 0.07 for p in piezas)
    assert any(p[0] == "Mesada nueva" for p in piezas)
    assert sum(p[3] for p in piezas if p[0].lower().startswith("alzada")) == 1


@pytest.mark.asyncio
async def test_una_alzada_que_quedo_con_la_medida_vieja_en_el_despiece_no_se_suma_dos_veces(client, db_session):
    """Contexto armó la alzada, se editó la mesada y al confirmar se rearmó con otro largo."""
    lectura = merge_alzada_tramos_into_dual_read(_lectura_y_confirmado()[0], alto_m=0.6, active=True)
    editada = copy.deepcopy(lectura)
    editada["sectores"][0]["tramos"][0].update(largo_m=_f(3.5), m2=_f(2.17))
    confirmado = merge_alzada_tramos_into_dual_read(editada, alto_m=0.6, active=True)
    r = calculate_quote({**copy.deepcopy(SILESTONE), "pieces": _extract_calc_pieces_from_dual_read(confirmado)})
    qid = await _guardar(db_session, {**r, "dual_read_result": editada, "verified_measurements": confirmado})
    resp = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert resp.status_code == 200, resp.text
    piezas = _piezas(await _bd(db_session, qid))
    assert sum(p[3] for p in piezas if p[0].lower().startswith("alzada")) == 1
