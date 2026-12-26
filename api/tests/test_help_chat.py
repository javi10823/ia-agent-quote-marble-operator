"""Chat de ayuda de cada paso: explica, no ejecuta (auditoría del chat de Valentina, 12/12)."""
import json
import types

import pytest

from app.modules.agent import help_chat as hc


@pytest.mark.parametrize("msg", ["dale", "ok", "listo", "seguí", "calculá", "Dale, seguí", "gracias"])
def test_avanzar(msg):
    assert hc.clasificar(msg) == "avanzar"


@pytest.mark.parametrize("msg", ["sacá el zócalo", "cambiá la pileta a Johnson", "agregá una pata a la isla"])
def test_cambio(msg):
    assert hc.clasificar(msg) == "cambio"


@pytest.mark.parametrize("msg", [
    "¿Qué pasa si saco el zócalo?", "¿De dónde sale el m² de material?", "qué es CORTE45",
    "¿Cambio el anticipo a 70/30?", "¿Cuánto sale con Negro Brasil?", "por qué se cobra flete x2",
])
def test_las_preguntas_son_preguntas(msg):
    assert hc.clasificar(msg) == "pregunta"


def test_textos_fijos_dicen_cerrar_y_apretar_el_boton():
    assert "Cerrá este chat" in hc.texto_avanzar("despiece") and "Confirmar y seguir" in hc.texto_avanzar("despiece")
    assert "Generar PDF" in hc.texto_avanzar("pdf")
    assert "calcul" not in hc.texto_avanzar("despiece").lower().replace("para continuar", "")


def test_solo_los_cuatro_pasos_son_ayuda():
    assert all(hc.es_scope_ayuda(s) for s in ("contexto", "despiece", "calculo", "pdf"))
    assert not hc.es_scope_ayuda("flujo") and not hc.es_scope_ayuda(None) and not hc.es_scope_ayuda("")


class _FakeMessages:
    def __init__(self):
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="El CORTE45 es un corte a 45 grados.")])


async def _correr(db_session, mensaje, scope, quote_id="hq1"):
    from app.models.quote import Quote, QuoteStatus
    from app.modules.agent.agent import AgentService
    q = Quote(id=quote_id, client_name="X", project="Y", material="Granito", status=QuoteStatus.DRAFT,
              messages=[{"role": "user", "content": "brief original"}],
              quote_breakdown={"material_name": "Granito", "total_ars": 1000})
    db_session.add(q)
    await db_session.commit()
    svc = AgentService.__new__(AgentService)
    fake = types.SimpleNamespace(messages=_FakeMessages())
    svc.client = fake
    out = []
    async for ch in svc.stream_chat(quote_id, q.messages, mensaje, None, None, db=db_session, scope=scope):
        out.append(ch)
    await db_session.refresh(q)
    return out, fake.messages.calls, q


@pytest.mark.asyncio
async def test_dale_en_un_chat_de_ayuda_no_llama_al_modelo_ni_calcula(db_session):
    out, calls, q = await _correr(db_session, "dale", "despiece")
    assert calls == []
    texto = "".join(c["content"] for c in out if c["type"] == "text")
    assert "Cerrá este chat" in texto and "Calculando" not in texto
    assert out[-1]["type"] == "done"
    assert q.messages == [{"role": "user", "content": "brief original"}]


@pytest.mark.asyncio
async def test_la_pregunta_va_sin_herramientas_y_no_guarda_nada(db_session):
    out, calls, q = await _correr(db_session, "¿Qué es CORTE45?", "calculo")
    assert len(calls) == 1 and "tools" not in calls[0]
    assert any(c["type"] == "text" and "CORTE45" in c["content"] for c in out)
    assert q.messages == [{"role": "user", "content": "brief original"}]
    assert q.quote_breakdown == {"material_name": "Granito", "total_ars": 1000}


@pytest.mark.asyncio
async def test_pedir_un_cambio_no_toca_el_presupuesto(db_session):
    out, calls, q = await _correr(db_session, "sacá el zócalo", "calculo")
    assert calls == []
    assert q.quote_breakdown == {"material_name": "Granito", "total_ars": 1000}


@pytest.mark.asyncio
async def test_un_corte_del_modelo_llega_como_error_visible(db_session):
    from app.models.quote import Quote, QuoteStatus
    from app.modules.agent.agent import AgentService
    db_session.add(Quote(id="hq9", client_name="X", project="Y", status=QuoteStatus.DRAFT, messages=[]))
    await db_session.commit()
    svc = AgentService.__new__(AgentService)

    class _Boom:
        async def create(self, **kw):
            raise RuntimeError("529")
    svc.client = types.SimpleNamespace(messages=_Boom())
    out = [c async for c in svc.stream_chat("hq9", [], "¿qué es CORTE45?", None, None, db=db_session, scope="pdf")]
    assert out[0]["type"] == "error" and out[0]["content"]
    assert out[-1]["type"] == "done" and out[-1].get("error") is True


@pytest.mark.asyncio
async def test_el_endpoint_acepta_scope_y_responde_sin_llamar_al_modelo(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    db_session.add(Quote(id="hq2", client_name="X", project="Y", status=QuoteStatus.DRAFT, messages=[]))
    await db_session.commit()
    r = await client.post("/api/quotes/hq2/chat", data={"message": "dale", "scope": "despiece"})
    assert r.status_code == 200
    chunks = [json.loads(l[6:]) for l in r.text.split("\n") if l.startswith("data: ")]
    assert any("Cerrá este chat" in c.get("content", "") for c in chunks)


def test_las_preguntas_no_activan_el_editor_de_tarjeta():
    from app.modules.agent.question_guard import is_pure_question
    for s in ("¿Qué pasa si saco el zócalo?", "¿Falta algún zócalo en la isla?"):
        assert is_pure_question(s)
