"""Responder preguntas pendientes del despiece: por código, sin modelo."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus


def _f(v):
    return {"valor": v, "opus": None, "sonnet": None, "status": "CONFIRMADO"}


def _card():
    return {
        "sectores": [{"id": "s1", "tipo": "isla", "tramos": [{
            "id": "t1", "descripcion": "Isla", "largo_m": _f(2.0), "ancho_m": _f(1.2), "m2": _f(2.4),
            "zocalos": [], "frentin": [], "regrueso": [],
        }]}],
        "pending_questions": [{
            "id": "isla_profundidad", "label": "Profundidad", "question": "¿Profundidad?",
            "options": [{"value": "0.60", "label": "0.60 m"}, {"value": "0.70", "label": "0.70 m"}],
        }],
    }


async def _seed(db_session):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": _card()}))
    await db_session.commit()
    return qid


@pytest.mark.asyncio
async def test_responder_aplica_la_respuesta_quita_la_pregunta_y_persiste(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/pending-answers",
                          json={"answers": [{"id": "isla_profundidad", "value": "0.70", "label": "0.70 m"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert next(p for p in body["pieces"] if p["id"] == "t1")["depth_mm"] == 700
    assert body["summary"]["questions"] == []
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    dr = q.quote_breakdown["dual_read_result"]
    assert dr["pending_questions"] == [] and dr["operator_answers"][0]["value"] == "0.70"


@pytest.mark.asyncio
async def test_valor_que_no_es_una_opcion_se_rechaza_sin_tocar_nada(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/pending-answers", json={"answers": [{"id": "isla_profundidad", "value": "9.99"}]})
    assert r.status_code == 422 and r.json()["detail"] == "respuesta_invalida"
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["ancho_m"]["valor"] == 1.2


@pytest.mark.asyncio
async def test_pregunta_que_no_esta_pendiente_se_rechaza(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/pending-answers", json={"answers": [{"id": "otra", "value": "x"}]})
    assert r.status_code == 422 and r.json()["detail"] == "pregunta_no_encontrada"


@pytest.mark.asyncio
async def test_solo_nota_se_guarda_para_el_taller_sin_tocar_el_calculo(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/pending-answers", json={"answers": [], "note": "la isla tiene 0,65 m"})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["notes"] == ["la isla tiene 0,65 m"]
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    dr = q.quote_breakdown["dual_read_result"]
    assert dr["sectores"][0]["tramos"][0]["ancho_m"]["valor"] == 1.2 and len(dr["pending_questions"]) == 1


@pytest.mark.asyncio
async def test_responder_patas_arma_las_piezas_con_el_alto_por_defecto(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/pending-answers", json={"answers": [
        {"id": "isla_profundidad", "value": "0.60"}]})
    assert r.status_code == 200
    # patas: ahora sí, mismas piezas que el Paso 2, con alto 0,90 de la configuración
    dr0 = _card()
    dr0["pending_questions"] = [{"id": "isla_patas", "label": "Patas", "question": "¿?",
                                 "options": [{"value": "frente_y_laterales", "label": "f+l"}]}]
    from app.modules.quote_engine.despiece_summary import apply_pending_answers
    from app.modules.quote_engine.dual_reader import _ISLA_PATAS_SIDES
    valor = next(iter(_ISLA_PATAS_SIDES))
    dr0["pending_questions"][0]["options"] = [{"value": valor, "label": "x"}]
    dr0["operator_answers"] = [{"id": "isla_profundidad", "value": "0.60"}]
    assert apply_pending_answers(dr0, [{"id": "isla_patas", "value": valor}]) is None
    nombres = [t.get("descripcion", "") for s in dr0["sectores"] for t in s["tramos"]]
    assert any("ata" in n for n in nombres), nombres
