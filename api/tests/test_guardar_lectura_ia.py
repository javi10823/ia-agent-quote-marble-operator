"""La lectura original de la IA se guarda siempre y no la pisan las ediciones."""
import copy
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.despiece_accuracy import guardar_lectura_ia


def _f(v):
    return {"valor": v, "opus": None, "sonnet": None, "status": "CONFIRMADO"}


def _card(largo=1.6):
    return {"source": "DUAL", "sectores": [{"id": "s1", "tipo": "cocina", "tramos": [{
        "id": "t1", "descripcion": "Mesada", "largo_m": _f(largo), "ancho_m": _f(0.6), "m2": _f(0.96),
        "zocalos": [], "frentin": [], "regrueso": [],
    }]}]}


def _largo(d):
    return d["sectores"][0]["tramos"][0]["largo_m"]["valor"]


# ── helper puro ──────────────────────────────────────────────────────────────

def test_guarda_copia_profunda_con_hash_y_origen():
    res = _card()
    bd = guardar_lectura_ia({}, res, "h1", "plano")
    assert bd["dual_read_ai_original"] == res and bd["dual_read_ai_original"] is not res
    res["sectores"][0]["tramos"][0]["largo_m"]["valor"] = 9.9  # editar el resultado vivo
    assert _largo(bd["dual_read_ai_original"]) == 1.6
    assert bd["dual_read_ai_original_hash"] == "h1"
    assert bd["dual_read_ai_original_origen"] == "plano"


def test_no_pisa_con_el_mismo_hash():
    bd = guardar_lectura_ia({}, _card(1.6), "h1", "plano")
    guardar_lectura_ia(bd, _card(2.0), "h1", "plano")
    assert _largo(bd["dual_read_ai_original"]) == 1.6


def test_pisa_si_cambio_el_hash():
    bd = guardar_lectura_ia({}, _card(1.6), "h1", "plano")
    guardar_lectura_ia(bd, _card(2.0), "h2", "plano")
    assert _largo(bd["dual_read_ai_original"]) == 2.0
    assert bd["dual_read_ai_original_hash"] == "h2"


def test_reintento_reemplaza_siempre():
    bd = guardar_lectura_ia({}, _card(1.6), "h1", "plano")
    guardar_lectura_ia(bd, _card(2.2), "h1", "reintento")
    assert _largo(bd["dual_read_ai_original"]) == 2.2
    assert bd["dual_read_ai_original_origen"] == "reintento"


def test_hash_none_dos_veces_no_pisa():
    bd = guardar_lectura_ia({}, _card(1.6), None, "texto")
    guardar_lectura_ia(bd, _card(2.0), None, "texto")
    assert _largo(bd["dual_read_ai_original"]) == 1.6


def test_copia_vieja_sin_hash_se_respeta():
    bd = {"dual_read_ai_original": _card(1.6)}
    guardar_lectura_ia(bd, _card(2.0), "h1", "plano")
    assert _largo(bd["dual_read_ai_original"]) == 1.6
    assert bd["dual_read_ai_original_hash"] == "h1"


# ── un PATCH de pieza no toca la copia original ──────────────────────────────

@pytest.mark.asyncio
async def test_editar_pieza_no_toca_la_copia_original(client, db_session):
    qid = str(uuid.uuid4())
    bd = guardar_lectura_ia({"dual_read_result": _card(1.6)}, _card(1.6), "h1", "plano")
    original = copy.deepcopy(bd["dual_read_ai_original"])
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito",
                         status=QuoteStatus.DRAFT, quote_breakdown=bd))
    await db_session.commit()
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1700})
    assert r.status_code == 200, r.text
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert _largo(q.quote_breakdown["dual_read_result"]) == 1.7
    assert q.quote_breakdown["dual_read_ai_original"] == original
    assert q.quote_breakdown["dual_read_ai_original_hash"] == "h1"


# ── el camino normal (con contexto) deja la copia ────────────────────────────

@pytest.mark.asyncio
async def test_camino_con_contexto_guarda_la_copia(db_session, monkeypatch):
    from app.modules.agent import agent as agent_mod
    from app.modules.quote_engine import context_analyzer, dual_reader

    async def _falsa_lectura(*a, **k):
        return _card(1.6)

    async def _falso_contexto(*a, **k):
        return {"assumptions": [], "pending_questions": []}

    monkeypatch.setattr(dual_reader, "dual_read_crop", _falsa_lectura)
    monkeypatch.setattr(context_analyzer, "build_context_analysis", _falso_contexto)

    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito",
                         status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()

    ok, _chunks = await agent_mod._run_dual_read(
        db_session, qid, b"plano-falso", extracted_cota_values=[1.6], plan_hash="hash-plano",
    )
    assert ok
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    bd = q.quote_breakdown
    assert bd.get("context_analysis_pending") is not None  # fue por el camino con contexto
    assert bd["dual_read_ai_original"]["sectores"][0]["tramos"][0]["id"] == "t1"
    assert bd["dual_read_ai_original_hash"] == "hash-plano"
    assert bd["dual_read_ai_original_origen"] == "plano"
