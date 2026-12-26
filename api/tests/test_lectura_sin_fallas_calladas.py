"""Que una lectura de plano fallida, de respaldo o cortada no pase callada.

Ningún test llama a un modelo: los lectores o el cliente de Anthropic están simulados.
"""
import io
import json
import uuid
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import dual_reader
from app.modules.quote_engine.piece_review import plan_warnings, tramo_review_reason, zocalo_review_reason


def _jpg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (200, 120), "white").save(out, format="JPEG")
    return out.getvalue()


def _modelo(largo=2.0, ancho=0.6, confident=0.95, zocalos=None):
    return {"sectores": [{"id": "cocina", "tipo": "cocina", "confident": confident, "tramos": [{
        "id": "t1", "descripcion": "Mesada", "largo_m": largo, "ancho_m": ancho,
        "m2": round(largo * ancho, 3), "zocalos": zocalos or [],
    }]}]}


def _tramo(result):
    return result["sectores"][0]["tramos"][0]


def _f(valor, status="CONFIRMADO"):
    return {"opus": None, "sonnet": None, "valor": valor, "status": status}


def _card(source, valor=2.0, status="CONFIRMADO"):
    return {"source": source, "sectores": [{"id": "cocina", "tipo": "cocina", "ambiguedades": [], "tramos": [{
        "id": "R1", "descripcion": "Mesada", "largo_m": _f(valor, status), "ancho_m": _f(0.6, status),
        "m2": _f(1.2, status), "zocalos": [], "frentin": [], "regrueso": [],
    }]}]}


# ── 2 · nunca promediar ──────────────────────────────────────────────────────

def test_diferencia_de_mas_de_1cm_es_conflicto_y_no_se_promedia():
    r = dual_reader.reconcile(_modelo(largo=2.00), _modelo(largo=2.06))  # 3 %: antes daba 2.03
    largo = _tramo(r)["largo_m"]
    assert largo["status"] == "CONFLICTO" and largo["valor"] in (2.00, 2.06)
    assert r["requires_human_review"] is True
    motivo = tramo_review_reason(_tramo(r))
    assert "2,00" in motivo and "2,06" in motivo


def test_hasta_1cm_no_es_conflicto_y_queda_una_lectura_real():
    r = dual_reader.reconcile(_modelo(largo=2.00), _modelo(largo=2.01))
    largo = _tramo(r)["largo_m"]
    assert largo["status"] != "CONFLICTO" and largo["valor"] == 2.00


def test_zocalo_con_alto_distinto_es_conflicto():
    a = _modelo(zocalos=[{"lado": "trasero", "ml": 2.0, "alto_m": 0.05}])
    b = _modelo(zocalos=[{"lado": "trasero", "ml": 2.0, "alto_m": 0.10}])
    z = _tramo(dual_reader.reconcile(a, b))["zocalos"][0]
    assert z["status"] == "CONFLICTO"
    assert "0,05" in zocalo_review_reason(z) and "0,10" in zocalo_review_reason(z)


def test_medida_que_vio_un_solo_lector_no_se_vuelve_cero():
    b = _modelo()
    del b["sectores"][0]["tramos"][0]["largo_m"]
    a = _modelo()
    del a["sectores"][0]["tramos"][0]["largo_m"]
    largo = _tramo(dual_reader.reconcile(a, _modelo(largo=2.0)))["largo_m"]
    assert (largo["valor"], largo["status"]) == (2.0, "CONFLICTO")
    assert _tramo(dual_reader.reconcile(a, b))["largo_m"]["valor"] is None
    assert _tramo(dual_reader._build_single_result(a, "SOLO_OPUS"))["largo_m"]["valor"] is None


# ── 1 · lectura de respaldo marcada DUDOSO ───────────────────────────────────

def _stub_vision(monkeypatch, sonnet, opus):
    async def fake(_bytes, model, **_kw):
        return opus if "opus" in model else sonnet
    monkeypatch.setattr(dual_reader, "_call_vision", fake)


@pytest.mark.asyncio
async def test_opus_falla_y_el_sonnet_inseguro_queda_dudoso(monkeypatch):
    _stub_vision(monkeypatch, _modelo(confident=0.5), {"error": "Timeout after 60s"})
    r = await dual_reader.dual_read_crop(b"x")
    assert _tramo(r)["largo_m"]["status"] == "DUDOSO" and _tramo(r)["ancho_m"]["status"] == "DUDOSO"
    assert r["requires_human_review"] is True and tramo_review_reason(_tramo(r))
    assert any("tardó demasiado" in w for w in plan_warnings(r))


@pytest.mark.asyncio
async def test_sonnet_falla_y_el_respaldo_queda_dudoso(monkeypatch):
    _stub_vision(monkeypatch, {"error": "boom"}, _modelo())
    r = await dual_reader.dual_read_crop(b"x")
    assert _tramo(r)["largo_m"]["status"] == "DUDOSO" and plan_warnings(r)


@pytest.mark.asyncio
async def test_sin_fallas_no_se_marca_nada(monkeypatch):
    _stub_vision(monkeypatch, _modelo(confident=0.95), {"error": "no se llama"})
    r = await dual_reader.dual_read_crop(b"x")
    assert tramo_review_reason(_tramo(r)) is None and plan_warnings(r) == []


def test_la_marca_de_respaldo_no_hace_volver_a_preguntar_la_isla():
    from app.modules.quote_engine.lectura_fallas import marcar_dudoso
    from app.modules.quote_engine.pending_questions import _isla_con_medida_del_plano

    card = _card("X")
    card["sectores"][0]["tipo"] = "isla"
    card["textos_por_ambiente"] = {"isla": []}
    marcar_dudoso(card)
    assert _isla_con_medida_del_plano(card) is True


# ── 7 · respuesta cortada ────────────────────────────────────────────────────

def _cliente(texto, stop_reason="max_tokens"):
    class _Messages:
        async def create(self, **_kw):
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=texto)], stop_reason=stop_reason, usage=None,
            )
    return lambda **_kw: SimpleNamespace(messages=_Messages())


@pytest.fixture
def modelo_cortado(monkeypatch):
    import anthropic

    def _poner(texto, stop_reason="max_tokens"):
        monkeypatch.setattr(anthropic, "AsyncAnthropic", _cliente(texto, stop_reason))
    return _poner


@pytest.mark.asyncio
async def test_lector_doble_registra_cortada(modelo_cortado):
    modelo_cortado('{"sectores": [{"id": "coc')
    r = await dual_reader._call_vision(b"x", "claude-sonnet-4-6")
    assert r["error"] == "respuesta_cortada"


@pytest.mark.asyncio
async def test_lector_por_regiones_registra_cortada(modelo_cortado):
    from app.modules.quote_engine import multi_crop_reader as mc

    modelo_cortado('{"regions": [{"id": "R')
    assert (await mc._call_global_topology(b"x", "claude-sonnet-4-6"))["error"] == "respuesta_cortada"
    region = {"id": "R1", "bbox_rel": {"x": 0.1, "y": 0.1, "w": 0.8, "h": 0.8}, "features": {}}
    from app.modules.quote_engine.cotas_extractor import Cota
    cotas = [Cota(text="2.00", value=2.0, x=100, y=20, width=20, height=10),
             Cota(text="0.60", value=0.6, x=20, y=60, width=20, height=10)]
    r = await mc._measure_region(_jpg(), (200, 120), region, cotas, "claude-sonnet-4-6", "")
    assert r["error"] == "respuesta_cortada"


@pytest.mark.asyncio
async def test_transcripcion_y_giro_registran_cortada(modelo_cortado):
    from app.modules.quote_engine.plan_orientation import upright
    from app.modules.quote_engine.vision_cotas import transcribe_cotas

    modelo_cortado('{"cotas": [{"tex')
    errores: list[str] = []
    assert await transcribe_cotas(_jpg(), errores=errores) == ([], [])
    assert errores == ["respuesta_cortada"]
    errores = []
    await upright(_jpg(), errores=errores)
    assert errores == ["respuesta_cortada"]


@pytest.mark.asyncio
async def test_armado_de_piezas_registra_cortada(modelo_cortado):
    from app.modules.quote_engine.scanned_plan_pieces import propose_pieces

    modelo_cortado('{"piezas": [{"nom')
    debug: dict = {}
    assert await propose_pieces(_jpg(), [2.0, 0.6], [], debug=debug) is None
    assert debug["error"] == "respuesta_cortada"


# ── 3 y 5 · lo que ve el operador ────────────────────────────────────────────

CAIDA = {"error": "global_topology_timeout"}


@pytest.fixture
def lectores(monkeypatch, tmp_path):
    """Simula todos los lectores de una foto. Cada test cambia el que falla."""
    from app.core import static
    from app.modules.agent import agent as agent_mod
    from app.modules.quote_engine import (multi_crop_reader, plan_orientation,
                                          scanned_plan_pieces, vision_cotas)
    from app.modules.quote_engine.cotas_extractor import Cota

    estado = {"cotas": [Cota(text="2.00", value=2.0, x=1, y=1, width=1, height=1),
                        Cota(text="0.60", value=0.6, x=1, y=1, width=1, height=1)],
              "error_cotas": None, "armado": None, "error_armado": None,
              "regiones": _card("MULTI_CROP"), "doble": _card("SOLO_SONNET")}

    async def fake_upright(b, model=None, errores=None):
        return b, 0

    async def fake_transcribe(b, model=None, notas_out=None, errores=None):
        if estado["error_cotas"]:
            errores.append(estado["error_cotas"])
            return [], []
        return list(estado["cotas"]), []

    async def fake_propose(*a, debug=None, **k):
        if estado["error_armado"]:
            debug["error"] = estado["error_armado"]
        return estado["armado"]

    async def fake_multi(*a, **k):
        return json.loads(json.dumps(estado["regiones"]))

    async def fake_dual(*a, **k):
        return json.loads(json.dumps(estado["doble"]))

    monkeypatch.setattr(plan_orientation, "upright", fake_upright)
    monkeypatch.setattr(vision_cotas, "transcribe_cotas", fake_transcribe)
    monkeypatch.setattr(scanned_plan_pieces, "propose_pieces", fake_propose)
    monkeypatch.setattr(multi_crop_reader, "read_plan_multi_crop", fake_multi)
    monkeypatch.setattr(dual_reader, "dual_read_crop", fake_dual)
    monkeypatch.setattr(agent_mod, "get_ai_config",
                        lambda: {"dual_read_enabled": True, "multi_crop_enabled": True})
    monkeypatch.setattr(static, "OUTPUT_DIR", tmp_path)
    return estado


async def _leer(db):
    from app.modules.agent.agent import _run_dual_read

    qid = str(uuid.uuid4())
    db.add(Quote(id=qid, client_name="C", project="P", material="Granito", status=QuoteStatus.DRAFT,
                 messages=[], quote_breakdown={"verified_context_analysis": {"answers": []}}))
    await db.commit()
    handled, chunks = await _run_dual_read(db, qid, _jpg(), user_message="")
    q = (await db.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db.refresh(q)
    return qid, handled, chunks, q.quote_breakdown


async def _despiece(client, qid):
    r = await client.get(f"/api/quotes/{qid}/pieces")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_lectura_sin_fallas_no_agrega_avisos(client, db_session, lectores):
    qid, *_ = await _leer(db_session)
    data = await _despiece(client, qid)
    assert not any("Falló" in w or "No se pud" in w for w in data["warnings"])
    assert not any(p["needs_review"] for p in data["pieces"])


@pytest.mark.asyncio
async def test_transcripcion_fallida_se_ve_en_el_despiece(client, db_session, lectores):
    lectores["error_cotas"] = "TimeoutError: "
    qid, *_ = await _leer(db_session)
    data = await _despiece(client, qid)
    assert any("No se pudieron leer las medidas" in w for w in data["warnings"])
    assert all(p["needs_review"] for p in data["pieces"])


@pytest.mark.asyncio
async def test_armado_cortado_pasa_al_siguiente_marcado(client, db_session, lectores):
    lectores["error_armado"] = "respuesta_cortada"
    qid, *_ = await _leer(db_session)
    data = await _despiece(client, qid)
    assert any("llegó cortada" in w for w in data["warnings"])
    assert all(p["needs_review"] for p in data["pieces"])


@pytest.mark.asyncio
async def test_todas_las_regiones_fallan_y_sigue_el_lector_siguiente(db_session, lectores):
    lectores["regiones"] = {**_card("MULTI_CROP", None, "DUDOSO"), "todas_las_regiones_fallaron": True}
    _, _, _, bd = await _leer(db_session)
    leido = bd["dual_read_result"]
    assert leido["source"] == "SOLO_SONNET" and _tramo(leido)["largo_m"]["status"] == "DUDOSO"
    assert any("por regiones" in w for w in plan_warnings(leido))


@pytest.mark.asyncio
async def test_si_el_siguiente_tambien_falla_quedan_las_filas_vacias(db_session, lectores):
    lectores["regiones"] = {**_card("MULTI_CROP", None, "DUDOSO"), "todas_las_regiones_fallaron": True}
    lectores["doble"] = {"error": "Both models failed"}
    _, handled, _, bd = await _leer(db_session)
    assert handled and bd["dual_read_result"]["source"] == "MULTI_CROP"
    assert _tramo(bd["dual_read_result"])["largo_m"]["valor"] is None


@pytest.mark.asyncio
async def test_si_nada_lee_el_plano_se_ve_en_el_despiece(client, db_session, lectores):
    lectores["regiones"] = CAIDA
    lectores["doble"] = {"error": "Both models failed", "opus_error": "respuesta_cortada"}
    qid, handled, chunks, _ = await _leer(db_session)
    assert handled is False
    assert any("No se pudo leer el plano" in c["content"] for c in chunks)
    data = await _despiece(client, qid)
    assert any("No se pudo leer el plano" in w and "cortada" in w for w in data["warnings"])


@pytest.mark.asyncio
async def test_read_plan_multi_crop_avisa_cuando_fallan_todas(monkeypatch):
    from app.modules.quote_engine import multi_crop_reader as mc

    async def fake_topology(*a, **k):
        return {"regions": [{"id": "R1", "features": {}}]}, {}

    async def fake_measure(*a, **k):
        return {"error": "region_timeout", "region_id": "R1"}

    monkeypatch.setattr(mc, "_get_or_build_topology", fake_topology)
    monkeypatch.setattr(mc, "_measure_region", fake_measure)
    r = await mc.read_plan_multi_crop(_jpg(), cotas=[])
    assert r["todas_las_regiones_fallaron"] is True
    assert any("1 de 1" in w and "tardó demasiado" in w for w in plan_warnings(r))
    assert not any("region_timeout" in a["texto"] for s in r["sectores"] for a in s["ambiguedades"])


@pytest.mark.asyncio
async def test_pagina_de_edificio_cortada(monkeypatch):
    import asyncio

    from app.modules.quote_engine import visual_edificio_parser as vp

    cliente = SimpleNamespace(messages=SimpleNamespace(create=lambda **_k: SimpleNamespace(
        content=[SimpleNamespace(text='{"lamina_id": "A')], stop_reason="max_tokens", usage=None)))
    r = await vp._extract_single_page(cliente, b"x", 1, asyncio.Semaphore(1))
    assert r["_extraction_failed"] and "cortada" in r["_error"]


# ── revisión del PR ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_plano_sin_numeros_no_es_una_falla(client, db_session, lectores):
    """Croquis o render con las medidas solo en el brief: transcripción vacía pero correcta."""
    lectores["cotas"] = []
    qid, *_ = await _leer(db_session)
    data = await _despiece(client, qid)
    assert not any("No se pudieron leer las medidas" in w for w in data["warnings"])
    assert not any(p["needs_review"] for p in data["pieces"])


@pytest.mark.asyncio
async def test_segunda_lectura_cortada_avisa(client, db_session, monkeypatch, tmp_path):
    crop = tmp_path / "crop.jpg"
    crop.write_bytes(_jpg())
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": {**_card("SOLO_SONNET"), "_crop_path": str(crop)}}))
    await db_session.commit()

    async def fake(*a, **k):
        return {**_modelo(), "_cortada": True}
    monkeypatch.setattr(dual_reader, "_call_vision", fake)

    r = await client.post(f"/api/quotes/{qid}/dual-read-retry")
    assert r.status_code == 200, r.text
    assert any("cortada" in w for w in plan_warnings(r.json()))
    assert _tramo(r.json())["largo_m"]["status"] == "DUDOSO"


NO_LEIDO = "No se pudo leer el plano."


async def _sin_lectura(db, **bd) -> str:
    qid = str(uuid.uuid4())
    db.add(Quote(id=qid, client_name="", project="", material="", messages=[], status=QuoteStatus.DRAFT,
                 quote_breakdown={"lectura_fallida": [NO_LEIDO], **bd}))
    await db.commit()
    return qid


@pytest.mark.asyncio
async def test_cargar_una_pieza_a_mano_quita_el_aviso(client, db_session):
    qid = await _sin_lectura(db_session)  # nada leyó el plano: no hay despiece
    r = await client.post(f"/api/quotes/{qid}/pieces",
                          json={"type": "encimera", "label": "Mesada", "width_mm": 2000, "depth_mm": 600, "quantity": 1})
    assert r.status_code == 200, r.text
    assert NO_LEIDO not in r.json()["warnings"]
    data = await _despiece(client, qid)
    assert len(data["pieces"]) == 1 and NO_LEIDO not in data["warnings"]


@pytest.mark.asyncio
@pytest.mark.parametrize("con_contexto", [True, False])
async def test_cargar_las_piezas_por_texto_quita_el_aviso(client, db_session, monkeypatch, con_contexto):
    from app.modules.agent.agent import AgentService

    async def fake_parse(*a, **k):
        return _card("TEXT")

    async def fake_ctx(*a, **k):
        if not con_contexto:
            raise RuntimeError("sin contexto")
        return {"data_known": [], "assumptions": [], "pending_questions": [], "_brief_analysis_raw": {}}

    monkeypatch.setattr("app.modules.quote_engine.text_parser.parse_brief_to_card", fake_parse)
    monkeypatch.setattr("app.modules.quote_engine.context_analyzer.build_context_analysis", fake_ctx)
    qid = await _sin_lectura(db_session)
    try:
        async for _ in AgentService().stream_chat(
            quote_id=qid, messages=[], user_message="mesada de 2.00 x 0.60",
            plan_bytes=None, plan_filename=None, db=db_session,
        ):
            pass
    except Exception:
        pass
    data = await _despiece(client, qid)
    assert data["pieces"] and NO_LEIDO not in data["warnings"]


@pytest.mark.asyncio
@pytest.mark.parametrize("bd,pedido,esperado", [
    ({"ambiente": {"clave": "bano", "etiqueta": "Baño"}}, None, "bano"),
    ({}, "lavadero", "lavadero"),
    ({}, None, "cocina"),
])
async def test_la_pieza_a_mano_va_al_ambiente_que_corresponde(client, db_session, bd, pedido, esperado):
    qid = await _sin_lectura(db_session, **bd)
    r = await client.post(f"/api/quotes/{qid}/pieces", json={
        "type": "encimera", "width_mm": 1000, "depth_mm": 600, "ambiente": pedido})
    assert r.status_code == 200, r.text
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert [s["id"] for s in q.quote_breakdown["dual_read_result"]["sectores"]] == [esperado]
