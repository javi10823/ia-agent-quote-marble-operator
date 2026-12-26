"""PR 2 — se registra el costo de TODAS las llamadas a la IA, y el tope mensual sigue contando
solo lo del agente. Todo con un cliente de Anthropic FALSO: nunca hay llamadas reales."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.core.database as _db_mod
from app.models.quote import Quote, QuoteStatus
from app.models.usage import TokenUsage
from app.modules.usage import registro
from app.modules.usage.registro import _costo_usd_vuelta, registrar_uso


def _uso(entrada=1000, salida=200, lectura=0, escritura=0):
    return SimpleNamespace(
        input_tokens=entrada, output_tokens=salida,
        cache_read_input_tokens=lectura, cache_creation_input_tokens=escritura,
    )


@pytest_asyncio.fixture
async def fabrica(db_engine, monkeypatch):
    """registrar_uso abre su propia sesión: la apuntamos a la base de prueba."""
    f = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(_db_mod, "AsyncSessionLocal", f)
    return f


async def _filas(fabrica):
    async with fabrica() as s:
        return list((await s.execute(select(TokenUsage))).scalars())


class _MensajesFalsos:
    """Imita client.messages: create() devuelve una respuesta con usage, stream() el streaming."""

    def __init__(self, texto, usage):
        self._texto, self._usage, self.llamadas = texto, usage, 0

    async def create(self, **kw):
        self.llamadas += 1
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self._texto)], usage=self._usage, stop_reason="end_turn")

    def stream(self, **kw):
        self.llamadas += 1
        final = SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self._texto)], usage=self._usage, stop_reason="end_turn")

        class _Ctx:
            async def __aenter__(s):
                return s

            async def __aexit__(s, *a):
                return False

            def __aiter__(s):
                async def _g():
                    if False:
                        yield None
                return _g()

            async def get_final_message(s):
                return final

        return _Ctx()


class _ClienteFalso:
    def __init__(self, texto="{}", usage=None):
        self.messages = _MensajesFalsos(texto, usage or _uso())


def test_costo_no_cambio_al_moverlo():
    # 1M de cada cosa con precios de sonnet y de opus
    assert _costo_usd_vuelta("claude-sonnet-4-6", 1_000_000, 1_000_000, 1_000_000, 1_000_000) == pytest.approx(3 + 15 + 0.3 + 3.75)
    assert _costo_usd_vuelta("claude-opus-4-6", 1_000_000, 0, 0, 0) == pytest.approx(5.0)
    assert _costo_usd_vuelta("claude-haiku-4-5", 0, 1_000_000, 0, 0) == pytest.approx(5.0)
    from app.modules.agent import agent
    assert agent._costo_usd_vuelta is registro._costo_usd_vuelta
    assert agent._PRECIOS_USD is registro._PRECIOS_USD


@pytest.mark.asyncio
async def test_registrar_uso_guarda_fila_con_costo_y_origen(fabrica):
    await registrar_uso("Q-1", "claude-opus-4-6", _uso(2000, 500, 100, 50), "lectura_plano")
    (fila,) = await _filas(fabrica)
    assert fila.origen == "lectura_plano" and fila.quote_id == "Q-1"
    assert fila.cost_usd == pytest.approx(round(_costo_usd_vuelta("claude-opus-4-6", 2000, 500, 100, 50), 6))
    assert (fila.input_tokens, fila.output_tokens, fila.cache_read_tokens, fila.cache_write_tokens) == (2000, 500, 100, 50)


@pytest.mark.asyncio
async def test_registrar_uso_toma_el_presupuesto_en_curso(fabrica):
    tok = registro.quote_id_actual.set("Q-ctx")
    try:
        await registrar_uso(None, "claude-sonnet-4-6", _uso(), "brief")
    finally:
        registro.quote_id_actual.reset(tok)
    (fila,) = await _filas(fabrica)
    assert fila.quote_id == "Q-ctx"


@pytest.mark.asyncio
async def test_registrar_uso_con_la_base_caida_no_rompe(monkeypatch, caplog):
    class _Caida:
        def __call__(self):
            raise RuntimeError("base caída")

    monkeypatch.setattr(_db_mod, "AsyncSessionLocal", _Caida())
    await registrar_uso("Q-1", "claude-opus-4-6", _uso(), "lectura_plano")  # no lanza
    assert "no se pudo registrar el costo" in caplog.text
    await registrar_uso("Q-1", "x", None, "gmail")  # usage None tampoco rompe


@pytest.mark.asyncio
async def test_dual_reader_registra_lectura_plano(fabrica):
    from app.modules.quote_engine import dual_reader

    cliente = _ClienteFalso(texto='{"sectores": []}', usage=_uso(3000, 800))
    import anthropic
    orig = anthropic.AsyncAnthropic
    anthropic.AsyncAnthropic = lambda *a, **k: cliente
    try:
        # la función crea su propio cliente; si usa otro nombre de módulo, el assert de abajo lo delata
        await dual_reader._call_vision(b"\xff\xd8\xff", "claude-opus-4-6")
    finally:
        anthropic.AsyncAnthropic = orig
    assert cliente.messages.llamadas == 1
    (fila,) = await _filas(fabrica)
    assert fila.origen == "lectura_plano"
    assert fila.cost_usd == pytest.approx(round(_costo_usd_vuelta("claude-opus-4-6", 3000, 800, 0, 0), 6))


@pytest.mark.asyncio
async def test_una_vuelta_del_agente_deja_una_sola_fila_agente(fabrica, db_session, monkeypatch):
    from app.modules.agent.agent import AgentService

    qid = f"Q-{uuid.uuid4().hex[:8]}"
    db_session.add(Quote(id=qid, client_name="Cliente", project="Obra", material="Granito",
                         messages=[], status=QuoteStatus.DRAFT))
    await db_session.commit()

    agent = AgentService()
    agent.client = _ClienteFalso(texto="Hola, ¿qué necesitás?", usage=_uso(1000, 200))
    async for _ in agent.stream_chat(
        quote_id=qid, messages=[], user_message="hola", plan_bytes=None, plan_filename=None, db=db_session,
    ):
        pass
    filas = await _filas(fabrica)
    assert agent.client.messages.llamadas == 1
    assert [f.origen for f in filas] == ["agente"]
    assert filas[0].quote_id == qid
    assert filas[0].cost_usd == pytest.approx(round(_costo_usd_vuelta("claude-sonnet-4-6", 1000, 200, 0, 0), 6), rel=0.5)


async def _config_con_tope(db, tope):
    import json
    await db.execute(text("DELETE FROM catalogs WHERE name='config'"))
    await db.execute(
        text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"),
        {"c": json.dumps({"ai_engine": {"monthly_budget_usd": tope, "enable_hard_limit": True}})},
    )
    await db.commit()


@pytest.mark.asyncio
async def test_tope_mensual_ignora_lectura_plano_pero_cuenta_agente(client, db_session):
    from datetime import datetime
    await _config_con_tope(db_session, 300)
    ahora = datetime.now()
    db_session.add(TokenUsage(quote_id="Q-x", cost_usd=400.0, origen="lectura_plano", created_at=ahora))
    await db_session.commit()

    # El tope se chequea antes de buscar el presupuesto: 404 "no encontrado" = pasó el tope.
    # Los 400 USD de lectura_plano NO lo disparan.
    r = await client.post("/api/quotes/Q-x/chat", data={"message": "hola"})
    assert r.status_code == 404 and "Presupuesto no encontrado" in r.text, r.text

    db_session.add(TokenUsage(quote_id="Q-x", cost_usd=301.0, origen="agente", created_at=ahora))
    await db_session.commit()
    r = await client.post("/api/quotes/Q-x/chat", data={"message": "hola"})
    assert r.status_code == 429, r.text


@pytest.mark.asyncio
async def test_fila_vieja_sin_origen_cuenta_para_el_tope(client, db_session):
    from datetime import datetime
    await _config_con_tope(db_session, 300)
    await db_session.execute(
        text("INSERT INTO token_usage (quote_id, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, model, iterations, cost_usd, created_at, origen) VALUES ('Q-x', 0, 0, 0, 0, 'sonnet', 1, 500, :n, NULL)"),
        {"n": datetime.now()},
    )
    await db_session.commit()
    r = await client.post("/api/quotes/Q-x/chat", data={"message": "hola"})
    assert r.status_code == 429, r.text


@pytest.mark.asyncio
async def test_dashboard_trae_por_origen(client, db_session):
    from datetime import datetime
    ahora = datetime.now()
    db_session.add_all([
        TokenUsage(quote_id="a", cost_usd=1.5, origen="agente", created_at=ahora),
        TokenUsage(quote_id="b", cost_usd=2.25, origen="lectura_plano", created_at=ahora),
        TokenUsage(quote_id="c", cost_usd=0.75, origen="lectura_plano", created_at=ahora),
    ])
    await db_session.commit()
    r = await client.get("/api/usage/dashboard")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["por_origen"] == {"agente": 1.5, "lectura_plano": 3.0}
    assert d["spent_usd"] == pytest.approx(1.5)  # el gasto del tope no incluye lectura_plano
