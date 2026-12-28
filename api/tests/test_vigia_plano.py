"""Avisos (sin confirmar) por lo que la lectura no miró y por lo confirmado que borra un plano nuevo."""
import io
import uuid

import pytest
from PIL import Image
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent import router as agent_router
from app.modules.agent.agent import _run_dual_read
from app.modules.quote_engine.calc_preserva import preservar_claves_pedido
from app.modules.quote_engine.vigia import alertas_lectura, anomalias_para_emitir, plano_sin_leer
from tests.test_lectura_sin_fallas_calladas import _jpg, lectores  # noqa: F401


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    """Nada de esto puede llegar al modelo: el cliente apunta a un puerto cerrado."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")


def _pdf(paginas: int) -> bytes:
    hojas = [Image.new("RGB", (300, 300), "white") for _ in range(paginas)]
    buf = io.BytesIO()
    hojas[0].save(buf, format="PDF", save_all=True, append_images=hojas[1:])
    return buf.getvalue()


def test_que_queda_sin_leer():
    assert plano_sin_leer("p.pdf", _pdf(1), None) is None
    assert plano_sin_leer("p.pdf", _pdf(3), None) == {"paginas": ["p.pdf", 3]}
    # las fotos son contexto; otro PDF es un plano que no se mide
    assert plano_sin_leer("p.pdf", _pdf(1), [(b"", "render.jpg"), (b"", "barra.pdf")]) == {"archivos": ["barra.pdf"]}
    assert plano_sin_leer("a.jpg", b"x", [(b"", "foto_del_lugar.jpg")]) is None
    assert plano_sin_leer("a.jpg", b"x", [(b"", "b.pdf")]) == {"archivos": ["b.pdf"]}
    assert plano_sin_leer("roto.pdf", b"no es un pdf", None) is None


def test_avisan_sin_pedir_confirmacion():
    bd = {"plano_sin_leer": {"paginas": ["p.pdf", 2], "archivos": ["barra.pdf"]}, "plano_reemplazado": True}
    avisos = alertas_lectura(bd)
    assert [a["codigo"] for a in avisos] == ["PLANO_SIN_LEER", "PLANO_SIN_LEER", "PLANO_REEMPLAZADO"]
    assert {a["severidad"] for a in avisos} == {"info"} and "2 páginas" in avisos[0]["texto"]
    assert anomalias_para_emitir(bd) == [] and alertas_lectura({**bd, "_enviado": True}) == []


def test_sobreviven_al_calculo():
    viejo = {"plano_sin_leer": {"archivos": ["x.pdf"]}, "plano_reemplazado": True}
    assert preservar_claves_pedido({}, viejo) == viejo


async def _crear(db, bd):
    qid = str(uuid.uuid4())
    db.add(Quote(id=qid, client_name="C", project="P", material="Granito", status=QuoteStatus.DRAFT,
                 messages=[], quote_breakdown=bd))
    await db.commit()
    return qid


async def _bd_de(db, qid):
    q = (await db.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db.refresh(q)
    return q.quote_breakdown


@pytest.mark.asyncio
@pytest.mark.parametrize("contexto", [{}, {"verified_context_analysis": {"answers": []}}])
async def test_la_lectura_guarda_lo_que_no_miro(db_session, lectores, contexto):  # noqa: F811
    qid = await _crear(db_session, dict(contexto))
    await _run_dual_read(db_session, qid, _jpg(), sin_leer={"paginas": ["p.pdf", 2]})
    bd = await _bd_de(db_session, qid)
    assert bd["plano_sin_leer"] == {"paginas": ["p.pdf", 2]} and "plano_reemplazado" not in bd


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmado", [True, False])
async def test_plano_distinto_avisa_solo_si_habia_medidas_confirmadas(db_session, lectores, confirmado):  # noqa: F811
    previo = {"dual_read_plan_hash": "otro", "plano_sin_leer": {"archivos": ["viejo.pdf"]},
              "verified_context_analysis": {"answers": []}}
    if confirmado:
        previo["verified_context"] = "MEDIDAS"
    qid = await _crear(db_session, previo)
    await _run_dual_read(db_session, qid, _jpg())
    bd = await _bd_de(db_session, qid)
    assert bool(bd.get("plano_reemplazado")) is confirmado
    assert "plano_sin_leer" not in bd  # era del plano anterior


@pytest.mark.asyncio
async def test_subir_otro_archivo_en_el_chat_avisa(client, db_session, monkeypatch, tmp_path):
    async def sin_modelo(**_kw):
        yield {"type": "done", "content": ""}

    monkeypatch.setattr(agent_router.agent_service, "stream_chat", sin_modelo)
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    qid = await _crear(db_session, {"verified_context": "MEDIDAS", "measurements_confirmed": True})
    r = await client.post(f"/api/quotes/{qid}/chat", data={"message": "plano nuevo"},
                          files={"plan_files": ("nuevo.jpg", _jpg(), "image/jpeg")})
    assert r.status_code == 200, r.text
    bd = await _bd_de(db_session, qid)
    assert bd["plano_reemplazado"] is True and "verified_context" not in bd


@pytest.mark.asyncio
async def test_un_pdf_de_dos_paginas_llega_avisado_hasta_el_presupuesto(db_session, lectores, monkeypatch):  # noqa: F811
    """El recorrido entero de la lectura de fondo, sin modelo."""
    import pdf2image
    from app.modules.agent.agent import AgentService

    monkeypatch.setattr(pdf2image, "convert_from_bytes", lambda *_a, **_k: [Image.new("RGB", (100, 100), "white")])
    qid = await _crear(db_session, {})
    async for _ in AgentService().stream_chat(quote_id=qid, messages=[], user_message="Adjunto el plano.",
                                              plan_bytes=_pdf(2), plan_filename="dos.pdf", db=db_session):
        pass
    bd = await _bd_de(db_session, qid)
    assert bd.get("dual_read_result") and bd["plano_sin_leer"] == {"paginas": ["dos.pdf", 2]}
