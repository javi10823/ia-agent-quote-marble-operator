"""Fase 2 del plan de lectura: el código queda listo para los modelos posteriores a 4.6.
Sin llamadas reales: el cliente de Anthropic es falso."""
from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import anthropic
import pytest
from anthropic._models import construct_type
from anthropic.resources.messages import AsyncMessages
from anthropic.types import Message
from PIL import Image

from app.core import modelos
from app.core.config import settings

NUEVO, VIEJO = "claude-sonnet-5-6", "claude-sonnet-4-6"


def _respuesta(texto: str, model: str = NUEVO):
    """Como la arma el SDK instalado: el bloque `thinking` queda como texto con `text=None`."""
    return construct_type(type_=Message, value={
        "id": "m", "type": "message", "role": "assistant", "model": model, "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": 10},
        "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": texto}],
    })


@pytest.fixture
def falso(monkeypatch):
    """Reemplaza el cliente; anota cada pedido y cada espera."""
    estado = SimpleNamespace(pedidos=[], esperas=[], texto="{}")

    async def create(**kw):
        estado.pedidos.append(kw)
        return _respuesta(estado.texto, kw["model"])

    monkeypatch.setattr(anthropic, "AsyncAnthropic",
                        lambda *a, **k: SimpleNamespace(messages=SimpleNamespace(create=create)))
    original = asyncio.wait_for

    async def wait_for(aw, timeout):
        estado.esperas.append(timeout)
        return await original(aw, timeout)

    monkeypatch.setattr(asyncio, "wait_for", wait_for)
    return estado


def _jpg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(buf, format="JPEG")
    return buf.getvalue()


# ── Reglas por modelo ──────────────────────────────────────────────────

@pytest.mark.parametrize("modelo,acepta", [
    ("claude-sonnet-4-6", True), ("claude-opus-4-6", True), ("claude-haiku-4-5", True),
    ("claude-haiku-4-5-20251001", True), ("claude-sonnet-4-20250514", True), ("claude-3-7-sonnet-20250219", True),
    ("claude-opus-4-7", False), ("claude-opus-4-8", False), ("claude-sonnet-5", False),
    ("claude-sonnet-5-5", False), ("claude-opus-5-6", False), ("claude-haiku-5-5", False), ("otro", False),
])
def test_quien_acepta_temperature(modelo, acepta):
    assert modelos.acepta_temperatura(modelo) is acepta


def test_los_modelos_hasta_4_6_reciben_lo_mismo_y_los_nuevos_mas_margen_y_espera():
    assert modelos.params_de_llamada(VIEJO, 100) == {"model": VIEJO, "max_tokens": 100, "temperature": 0}
    assert modelos.params_de_llamada(VIEJO, 100, temperatura_cero=False) == {"model": VIEJO, "max_tokens": 100}
    assert modelos.params_de_llamada(NUEVO, 100) == {"model": NUEVO, "max_tokens": 16000}
    assert modelos.espera_de(VIEJO, 25) == 25 and modelos.espera_de(NUEVO, 25) == 60
    assert modelos.espera_de(NUEVO, 86400) == 86400  # el modo lote del banco


# ── Cada lector, con respuesta que empieza razonando ───────────────────

async def _orientacion(m, falso, monkeypatch):
    from app.modules.quote_engine import plan_orientation
    falso.texto = '{"derecha": "B"}'
    errores: list = []
    await plan_orientation.upright(_jpg(), model=m, errores=errores)
    assert not errores


async def _transcripcion(m, falso, monkeypatch):
    from app.modules.quote_engine.vision_cotas import transcribe_cotas
    falso.texto = '{"cotas": [{"valor": 2.15, "x": 0.5, "y": 0.5}], "areas_m2": [], "notas": ["zócalo"]}'
    errores, notas = [], []
    await transcribe_cotas(_jpg(), model=m, errores=errores, notas_out=notas)
    assert not errores and notas


async def _multi_global(m, falso, monkeypatch):
    from app.modules.quote_engine.multi_crop_reader import _call_global_topology
    falso.texto = '{"regions": [], "marca": 1}'
    assert (await _call_global_topology(_jpg(), m))["marca"] == 1


async def _doble(m, falso, monkeypatch):
    from app.modules.quote_engine.dual_reader import _call_vision
    falso.texto = '{"sectores": [], "marca": 1}'
    assert (await _call_vision(_jpg(), m, timeout=30))["marca"] == 1


async def _parser_de_texto(m, falso, monkeypatch):
    from app.modules.quote_engine import text_parser
    monkeypatch.setattr(settings, "ANTHROPIC_MODEL", m)
    falso.texto = json.dumps({"pieces": [{"description": "Mesada", "largo": 1.5, "prof": 0.6}]})
    assert (await text_parser.parse_measurements("mesada 1.5 x 0.6", "granito"))["pieces"]


async def _separador(m, falso, monkeypatch):
    from app.modules.quote_engine.brief_splitter import _call_llm
    monkeypatch.setattr(settings, "ANTHROPIC_MODEL", m)
    falso.texto = '{"secciones": []}'
    assert await _call_llm("1. mesada") == {"secciones": []}


async def _gmail(m, falso, monkeypatch):
    from app.modules.gmail import classify
    visto = []
    monkeypatch.setattr(classify, "parse_classification", lambda t: visto.append(t) or {})
    falso.texto = "respuesta"
    await classify.classify_message({"subject": "x"}, model=m)
    assert visto == ["respuesta"]


async def _tarjeta(m, falso, monkeypatch):
    from app.modules.agent.card_editor import extract_card_patch
    monkeypatch.setattr(settings, "ANTHROPIC_MODEL", m)
    falso.texto = '[{"op": "x"}]'
    assert await extract_card_patch("cambiá el largo", {"sectores": []})


async def _verificador(m, falso, monkeypatch):
    from app.modules.agent import plan_verifier
    monkeypatch.setattr(plan_verifier, "VERIFIER_MODEL", m)
    falso.texto = '{"ok": false, "discrepancias": [{"pieza": "M1"}]}'
    assert await plan_verifier.verify_plan_reading(_jpg(), "p.jpg", "2.15")


# (lector, max_tokens de siempre, manda temperature, espera de siempre)
LECTORES = [
    (_orientacion, 100, True, 25.0), (_transcripcion, 2000, True, 45.0), (_multi_global, 1500, True, 60),
    (_doble, 3000, True, 30), (_parser_de_texto, 4000, True, None), (_separador, 2000, True, None),
    (_gmail, 300, True, 30.0), (_tarjeta, 1500, False, None), (_verificador, 2000, False, None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("lector,max_tokens,temp,espera", LECTORES, ids=[f[0].__name__ for f in LECTORES])
@pytest.mark.parametrize("modelo", [VIEJO, NUEVO])
async def test_cada_lector(lector, max_tokens, temp, espera, modelo, falso, monkeypatch):
    await lector(modelo, falso, monkeypatch)
    pedido = falso.pedidos[0]
    nuevo = modelo == NUEVO
    assert pedido["model"] == modelo
    assert pedido["max_tokens"] == (16000 if nuevo else max_tokens)
    assert ("temperature" in pedido) is (temp and not nuevo)
    if espera:
        assert falso.esperas[0] == (max(espera, 60) if nuevo else espera)


@pytest.mark.asyncio
async def test_lector_por_regiones_con_razonamiento(falso):
    from app.modules.quote_engine.cotas_extractor import Cota
    from app.modules.quote_engine.multi_crop_reader import _measure_region

    falso.texto = '{"largo_m": 2.15, "ancho_m": 0.6}'
    cotas = [Cota(text=str(v), value=v, x=x, y=y, width=30, height=12) for v, x, y in ((2.15, 400, 150), (0.6, 120, 300))]
    region = {"id": "R1", "bbox_rel": {"x": 0.1, "y": 0.2, "w": 0.8, "h": 0.5}}
    res = await _measure_region(_jpg(), (800, 600), region, cotas, NUEVO)
    assert not res.get("error"), res
    assert falso.pedidos[0]["max_tokens"] == 16000 and "temperature" not in falso.pedidos[0]
    assert falso.esperas[0] == 60


@pytest.mark.asyncio
async def test_edificio_con_razonamiento():
    from app.modules.quote_engine.visual_edificio_parser import _extract_single_page

    cliente = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: _respuesta('{"piezas": []}')))
    pagina = await _extract_single_page(cliente, _jpg(), 1, asyncio.Semaphore(1))
    assert pagina["_extraction_failed"] is False


@pytest.mark.asyncio
async def test_brief_analyzer_con_razonamiento(falso, monkeypatch):
    from app.modules.quote_engine import brief_analyzer

    monkeypatch.setattr(brief_analyzer, "BRIEF_ANALYZER_MODEL", NUEVO)
    falso.texto = '{"client_name": "Zz"}'
    await brief_analyzer.analyze_brief("cliente Zz, mesada de cocina en granito")
    assert falso.pedidos and "temperature" not in falso.pedidos[0]
    assert falso.pedidos[0]["max_tokens"] == 16000 and falso.esperas[0] == 60


# ── El «Opus» fijo sale de la configuración ────────────────────────────

def test_no_queda_ningun_opus_4_6_escrito_fuera_de_la_configuracion():
    app_dir = Path(__file__).resolve().parents[1] / "app"
    con_literal = [p.name for p in app_dir.rglob("*.py")
                   if any(f"{q}claude-opus-4-6{q}" in p.read_text() for q in "\"'")]
    assert con_literal == ["config.py"]
    assert settings.model_fields["OPUS_MODEL"].default == "claude-opus-4-6"


@pytest.mark.asyncio
async def test_el_segundo_lector_usa_opus_model_y_la_config_manda(monkeypatch):
    from app.modules.agent.tools import catalog_tool
    from app.modules.quote_engine import dual_reader

    llamados = []

    async def vision(crop, model, **kw):
        llamados.append(model)
        return {"error": "x"}

    monkeypatch.setattr(dual_reader, "_call_vision", vision)
    monkeypatch.setattr(settings, "OPUS_MODEL", "claude-opus-5-6")
    for cfg, esperado in (({}, "claude-opus-5-6"), ({"opus_model": "claude-opus-5-5"}, "claude-opus-5-5")):
        llamados.clear()
        monkeypatch.setattr(catalog_tool, "get_ai_config", lambda: cfg)
        await dual_reader.dual_read_crop(_jpg(), dual_enabled=True)
        assert llamados[1] == esperado


# ── Precios del registro ───────────────────────────────────────────────

@pytest.mark.parametrize("modelo,entrada,salida,lectura,escritura", [
    ("claude-opus-4-6", 5.0, 25.0, 0.50, 6.25), ("claude-opus-5", 5.0, 25.0, 0.50, 6.25),
    ("claude-opus-5-5", 4.0, 20.0, 0.20, 5.0), ("claude-opus-5-6", 4.0, 20.0, 0.20, 5.0),
    ("claude-sonnet-4-6", 3.0, 15.0, 0.30, 3.75), ("claude-sonnet-4-20250514", 3.0, 15.0, 0.30, 3.75),
    ("claude-sonnet-5", 2.0, 10.0, 0.20, 2.5), ("claude-sonnet-5-5", 2.0, 10.0, 0.10, 2.5),
    ("claude-sonnet-5-6", 2.0, 10.0, 0.10, 2.5), ("claude-haiku-4-5-20251001", 1.0, 5.0, 0.10, 1.25),
    ("claude-sonnet-5-9", 3.0, 15.0, 0.30, 3.75),  # desconocido: el más caro de la familia
])
def test_precio_por_modelo(modelo, entrada, salida, lectura, escritura):
    from app.modules.usage.registro import _costo_usd_vuelta

    m = 1_000_000
    assert [_costo_usd_vuelta(modelo, *u) for u in ((m, 0, 0, 0), (0, m, 0, 0), (0, 0, m, 0), (0, 0, 0, m))] \
        == pytest.approx([entrada, salida, lectura, escritura])


def test_haiku_5_5_cambia_de_precio_pasados_los_100_mil_tokens_de_entrada():
    from app.modules.usage.registro import _costo_usd_vuelta

    assert _costo_usd_vuelta("claude-haiku-5-5", 100_000, 0, 0, 0) == pytest.approx(0.01)
    assert _costo_usd_vuelta("claude-haiku-5-5", 60_000, 1000, 50_000, 0) == pytest.approx(
        (60_000 * 0.5 + 1000 * 2.5 + 50_000 * 0.05) / 1e6)


# ── Tope de gasto del banco ────────────────────────────────────────────

@pytest.fixture
def banco(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import bench_planos

    enviados = []

    async def create(self, **kw):
        enviados.append(kw)
        return _respuesta("ok", kw["model"])

    monkeypatch.setattr(AsyncMessages, "create", create)
    bench_planos._contar_tokens()
    monkeypatch.setitem(bench_planos.GASTO, "tope", 1.0)
    for k, v in (("gastado", 0.0), ("reservado", 0.0), ("cortado", False)):
        monkeypatch.setitem(bench_planos.GASTO, k, v)
    for k, v in (("on", False), ("pend", []), ("tarea", None)):
        monkeypatch.setitem(bench_planos.BATCH, k, v)
    bench_planos.enviados = enviados
    return bench_planos


def _pedido(max_tokens=16000):
    return {"model": "claude-sonnet-5-5", "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "data": "A" * 500_000}},
                {"type": "text", "text": "hola"}]}]}


def test_peor_caso_cuenta_la_salida_entera_y_no_el_base64(banco):
    assert 0.16 < banco.peor_caso(_pedido()) < 0.18  # 16000 × US$ 10/M + imagen 4784 × US$ 2,5/M


@pytest.mark.asyncio
async def test_no_se_manda_lo_que_no_entra_en_el_tope(banco):
    await AsyncMessages.create(None, **_pedido())
    assert banco.GASTO["reservado"] == 0 and banco.GASTO["gastado"] == pytest.approx((10 * 2 + 10 * 10) / 1e6)
    banco.GASTO["tope"] = 0.1
    with pytest.raises(banco.TopeDeGasto):
        await AsyncMessages.create(None, **_pedido())
    assert len(banco.enviados) == 1 and banco.GASTO["cortado"]
    assert not issubclass(banco.TopeDeGasto, Exception)  # los lectores no se la tragan


@pytest.mark.asyncio
async def test_en_lote_el_peor_caso_de_la_tanda_se_calcula_antes_de_enviar(banco, falso, monkeypatch):
    creados = []

    async def crear_lote(**kw):
        creados.append(kw)
        raise AssertionError("no tenía que enviarse")

    lotes = SimpleNamespace(create=crear_lote)
    monkeypatch.setattr(anthropic, "AsyncAnthropic",
                        lambda *a, **k: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(batches=lotes))))
    banco.BATCH["on"] = True
    banco.GASTO["tope"] = 0.2  # cada pedido en lote cabe (~0,086); los tres juntos no
    futuros = [asyncio.get_running_loop().create_future() for _ in range(3)]
    banco.BATCH["pend"] = [(_pedido(), f) for f in futuros]
    await banco._enviar_lote()
    assert not creados and banco.GASTO["cortado"] and banco.GASTO["reservado"] == 0
    assert all(isinstance(f.exception(), banco.TopeDeGasto) for f in futuros)


@pytest.mark.asyncio
async def test_en_lote_se_cobra_a_mitad_de_precio_y_se_libera_la_reserva(banco, monkeypatch):
    mensaje = _respuesta("ok", "claude-sonnet-5-5")

    async def crear(**kw):
        return SimpleNamespace(id="b", processing_status="ended")

    async def resultados(_id):
        async def gen():
            yield SimpleNamespace(custom_id="r0", result=SimpleNamespace(type="succeeded", message=mensaje))
        return gen()

    lotes = SimpleNamespace(create=crear, results=resultados)
    monkeypatch.setattr(anthropic, "AsyncAnthropic",
                        lambda *a, **k: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(batches=lotes))))
    banco.BATCH["on"] = True
    futuro = asyncio.get_running_loop().create_future()
    banco.BATCH["pend"] = [(_pedido(), futuro)]
    await banco._enviar_lote()
    assert futuro.result() is mensaje
    assert banco.GASTO["reservado"] == pytest.approx(0) and banco.GASTO["gastado"] == pytest.approx(60 / 1e6)


@pytest.mark.asyncio
async def test_un_timeout_cuenta_el_peor_caso_y_un_error_de_la_api_no(banco, monkeypatch):
    errores = [TimeoutError(), type("E", (Exception,), {"status_code": 400})()]

    async def falla(self, **kw):
        raise errores.pop(0)

    monkeypatch.setattr(AsyncMessages, "create", falla)
    banco._contar_tokens()
    for esperado in (banco.peor_caso(_pedido()),) * 2:
        with pytest.raises(Exception):
            await AsyncMessages.create(None, **_pedido())
        assert banco.GASTO["gastado"] == pytest.approx(esperado, rel=0.01) and banco.GASTO["reservado"] == 0


@pytest.mark.asyncio
async def test_la_corrida_cortada_no_se_puntua_y_sale_con_error(banco, monkeypatch, tmp_path, capsys):
    for nombre in ("c01", "c02"):
        (tmp_path / nombre).mkdir()
        (tmp_path / nombre / "etapa1.json").write_text("{}")
        (tmp_path / nombre / "esperado.json").write_text(
            '{"m2_mesadas": 1, "zocalo_ml": 0, "tramos_en_blanco": 0}')

    async def correr(caso):
        await AsyncMessages.create(None, **_pedido())
        return banco.metricas(None)

    async def sin_verificar():
        return None

    monkeypatch.setattr(banco, "correr", correr)
    monkeypatch.setattr(banco, "verificar_modelos", sin_verificar)
    monkeypatch.setenv("BENCH_CONCURRENCIA", "1")
    monkeypatch.setattr(sys, "argv", ["bench", "--dir", str(tmp_path), "--tope-usd", "0.17", "--n", "2", "--puntuar"])
    with pytest.raises(SystemExit) as fin:
        await banco.main()
    salida = capsys.readouterr().out
    assert fin.value.code == 2 and "CORTADO por el tope" in salida
    assert not list((tmp_path / "resultados").glob("*.md"))
