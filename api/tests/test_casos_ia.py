"""Casos de la IA (PR 9): cada presupuesto verificado se guarda como caso (fila + planos).

Sin tráfico real: Drive, la generación de documentos y la IA van con dobles.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.caso_ia import CasoIA
from app.models.usage import TokenUsage
from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import caso_ia as constructor
from app.modules.quote_engine import casos_ia as servicio

LECTURA = {"sectores": [{"tramos": [{"largo_m": 2.0, "ancho_m": 0.6}]}]}
FINAL = {"sectores": [{"tramos": [{"largo_m": 2.1, "ancho_m": 0.6}]}]}
CONFIRMADO = {"sectores": [{"tramos": [{"largo_m": 2.1, "ancho_m": 0.6}]}]}


def _bd(**extra):
    bd = {
        "material_name": "Silestone Blanco Norte", "material_m2": 1.3, "total_ars": 100000, "total_usd": 800,
        "mo_items": [{"description": "Colocacion", "quantity": 1.3, "unit_price": 60000, "total": 78000}],
        "dual_read_ai_original": LECTURA, "dual_read_result": FINAL, "verified_measurements": CONFIRMADO,
        "correction_feedback": [{"action": "edit", "reason": "medida_mal_leida"}],
        "despiece_accuracy": {"pct_acierto": 50.0},
    }
    bd.update(extra)
    return bd


# ───────────────────────── constructor puro ─────────────────────────

def _q(**kw):
    base = dict(messages=[], quote_breakdown=_bd(), notes=None, web_input=None, source_files=[], vigia=None,
                client_name="Ana", client_phone="341", client_email="a@a.com", localidad="Rosario", project="Casa",
                material="Silestone", total_ars=1, total_usd=2, source="operator",
                created_at=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc))
    base.update(kw)
    return SimpleNamespace(**base)


def test_el_brief_es_el_primer_mensaje_del_operador():
    q = _q(messages=[{"role": "assistant", "content": "hola"}, {"role": "user", "content": " Cocina de 2 m "},
                     {"role": "user", "content": "otro"}])
    assert constructor.extraer_brief(q) == "Cocina de 2 m"


def test_el_brief_acepta_bloques_de_texto():
    q = _q(messages=[{"role": "user", "content": [{"type": "image", "source": {}}, {"type": "text", "text": "Mirá el plano"}]}])
    assert constructor.extraer_brief(q) == "Mirá el plano"


def test_sin_mensajes_el_brief_sale_de_brief_original_y_despues_de_notas_y_web_input():
    assert constructor.extraer_brief(_q(quote_breakdown=_bd(brief_original="Pedido original"))) == "Pedido original"
    assert constructor.extraer_brief(_q(notes="Nota del chatbot")) == "Nota del chatbot"
    assert constructor.extraer_brief(_q(web_input={"material": "Granito"})) == '{"material": "Granito"}'
    assert constructor.extraer_brief(_q(quote_breakdown={})) is None


def test_estado_verificado_solo_con_lectura_de_la_ia_y_despiece_final():
    assert constructor.estado_del_caso(LECTURA, FINAL) == "verificado"
    assert constructor.estado_del_caso(None, FINAL) == "parcial"
    assert constructor.estado_del_caso(LECTURA, None) == "parcial"


def test_costo_suma_por_origen_y_las_filas_viejas_cuentan_como_agente():
    usos = [{"origen": "agente", "cost_usd": 0.5, "input_tokens": 10, "output_tokens": 5},
            {"origen": None, "cost_usd": 0.25, "input_tokens": 1, "output_tokens": 1},
            {"origen": "lectura_plano", "cost_usd": 1.0, "input_tokens": 100, "output_tokens": 50}]
    c = constructor.resumir_costo(usos)
    assert c == {"total_usd": 1.75, "llamadas": 3, "tokens_entrada": 111, "tokens_salida": 56,
                 "por_origen": {"agente": 0.75, "lectura_plano": 1.0}}
    assert constructor.resumir_costo([])["total_usd"] == 0 and constructor.resumir_costo(None)["por_origen"] == {}


def test_tiempos_toman_el_primer_evento_de_cada_tipo():
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    ev = [{"event_type": "docs.generated", "created_at": t0 + timedelta(minutes=30)},
          {"event_type": "docs.generated", "created_at": t0 + timedelta(minutes=10)},
          {"event_type": "quote.context_confirmed", "created_at": t0 + timedelta(minutes=5)},
          {"event_type": "otro", "created_at": t0}]
    t = constructor.resumir_tiempos(_q(), ev)
    assert t == {"creado": t0.isoformat(),   # sin quote.created: cae a quote.created_at
                 "contexto_confirmado": (t0 + timedelta(minutes=5)).isoformat(),
                 "primer_pdf": (t0 + timedelta(minutes=10)).isoformat()}
    assert constructor.resumir_tiempos(_q(), [])["primer_pdf"] is None


def test_construir_datos_arma_cada_campo():
    q = _q(messages=[{"role": "user", "content": "Cocina"}],
           source_files=[{"filename": "plano.pdf", "type": "application/pdf", "size": 123, "drive_file_id": "d1"},
                         {"filename": "sin_hash.jpg", "size": 5}],
           vigia={"n": 1, "textos": ["m² raros"], "at": "2026-12-01"})
    d = constructor.construir_datos(
        q, usos=[{"origen": "agente", "cost_usd": 0.1}], eventos=[],
        hashes={"plano.pdf": "abc"}, modelos={"planos": "p", "agente": "a"}, version_app="deadbeef")
    assert d["brief"] == "Cocina"
    assert d["lectura_ia"] == LECTURA and d["despiece_confirmado"] == CONFIRMADO and d["despiece_final"] == FINAL
    assert d["correcciones"] == [{"action": "edit", "reason": "medida_mal_leida"}]
    assert d["precision"] == {"pct_acierto": 50.0}
    assert d["calculo"] == {"material": "Silestone Blanco Norte", "material_m2": 1.3, "total_ars": 100000, "total_usd": 800,
                            "mano_de_obra": [{"descripcion": "Colocacion", "cantidad": 1.3, "total": 78000}]}
    assert d["archivos"][0] == {"nombre": "plano.pdf", "sha256": "abc", "bytes": 123, "mime": "application/pdf",
                                "ruta": None, "drive_file_id": "d1", "copiado": False}
    assert d["archivos"][1]["sha256"] is None
    assert d["modelos"] == {"planos": "p", "agente": "a"} and d["version_app"] == "deadbeef"
    assert d["costo"]["total_usd"] == 0.1
    assert d["alertas_vigia"] == {"n": 1, "textos": ["m² raros"], "at": "2026-12-01"}
    assert d["cliente"] == {"nombre": "Ana", "telefono": "341", "email": "a@a.com", "localidad": "Rosario", "proyecto": "Casa"}
    assert d["origen_pedido"] == "operator"
    assert set(d) == {"brief", "lectura_ia", "despiece_confirmado", "despiece_final", "correcciones", "precision", "calculo",
                      "archivos", "modelos", "version_app", "costo", "tiempos", "alertas_vigia", "cliente", "origen_pedido"}


def test_construir_datos_no_rompe_con_un_presupuesto_vacio():
    d = constructor.construir_datos(_q(quote_breakdown=None, messages=None, source_files=None))
    assert d["brief"] is None and d["lectura_ia"] is None and d["correcciones"] == [] and d["archivos"] == []
    assert constructor.estado_del_caso(d["lectura_ia"], d["despiece_final"]) == "parcial"


# ───────────────────────── servicio + endpoints ─────────────────────────

@pytest.fixture
def salida(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(servicio, "_libre_mb", lambda _ruta: 10_000.0)
    return tmp_path


def _plano(salida, qid, nombre="plano.pdf", contenido=b"%PDF-1 plano"):
    d = salida / qid / "sources"
    d.mkdir(parents=True, exist_ok=True)
    (d / nombre).write_bytes(contenido)


async def _quote(db_session, qid="c1", status=QuoteStatus.DRAFT, bd=None, archivos=True, **kw):
    db_session.add(Quote(
        id=qid, client_name="Ana", project="Casa", material="Silestone", status=status,
        messages=[{"role": "user", "content": "Cocina con pileta"}],
        quote_breakdown=_bd() if bd is None else bd,
        source_files=[{"filename": "plano.pdf", "type": "application/pdf", "size": 12}] if archivos else None, **kw))
    await db_session.commit()


@pytest.fixture
def docs_ok():
    """Doble de la generación de documentos y de Drive: nada sale del proceso."""
    ok = {"ok": True, "pdf_url": "/files/c1/x.pdf", "excel_url": "/files/c1/x.xlsx", "filename_base": None}
    with patch("app.modules.agent.tools.document_tool.generate_documents", new=AsyncMock(return_value=ok)), \
         patch("app.modules.agent.tools.drive_tool.upload_to_drive", new=AsyncMock(return_value={"ok": False})), \
         patch("app.modules.agent.tools.validation_tool.validate_despiece", return_value=SimpleNamespace(errors=[])):
        yield


async def _casos(db_session):
    db_session.expire_all()
    return (await db_session.execute(select(CasoIA))).scalars().all()


@pytest.mark.asyncio
async def test_generar_el_pdf_crea_el_caso_con_su_plano(client, db_session, salida, docs_ok):
    await _quote(db_session)
    _plano(salida, "c1")
    r = await client.post("/api/quotes/c1/generate")
    assert r.status_code == 200
    [caso] = await _casos(db_session)
    assert caso.quote_id == "c1" and caso.estado == "verificado" and caso.version_esquema == 1
    assert caso.datos["brief"] == "Cocina con pileta"
    a = caso.datos["archivos"][0]
    assert a["copiado"] is True and a["ruta"] == "_casos/c1/plano.pdf" and len(a["sha256"]) == 64
    assert (salida / "_casos" / "c1" / "plano.pdf").read_bytes() == b"%PDF-1 plano"


@pytest.mark.asyncio
async def test_regenerar_actualiza_el_caso_y_no_lo_duplica(client, db_session, salida, docs_ok):
    await _quote(db_session)
    _plano(salida, "c1")
    assert (await client.post("/api/quotes/c1/generate")).status_code == 200
    antes = (await _casos(db_session))[0].actualizado
    # el operador cambió el plano y el despiece
    _plano(salida, "c1", contenido=b"%PDF-1 plano NUEVO")
    q = (await db_session.execute(select(Quote).where(Quote.id == "c1"))).scalar_one()
    q.quote_breakdown = _bd(dual_read_result=CONFIRMADO, total_ars=222)
    await db_session.commit()
    r = await client.post("/api/quotes/c1/regenerate")
    assert r.status_code == 200
    casos = await _casos(db_session)
    assert len(casos) == 1 and casos[0].datos["calculo"]["total_ars"] == 222
    assert casos[0].actualizado > antes
    assert (salida / "_casos" / "c1" / "plano.pdf").read_bytes() == b"%PDF-1 plano NUEVO"   # el sha256 cambió: se recopió


@pytest.mark.asyncio
async def test_validar_tambien_registra_el_caso(client, db_session, salida, docs_ok):
    await _quote(db_session)
    with patch("app.modules.agent.tools.drive_tool.upload_to_drive", new=AsyncMock(return_value={"ok": False})):
        r = await client.post("/api/quotes/c1/validate")
    assert r.status_code == 200
    assert [c.quote_id for c in await _casos(db_session)] == ["c1"]


@pytest.mark.asyncio
async def test_si_registrar_el_caso_falla_el_pdf_sale_igual(client, db_session, salida, docs_ok):
    await _quote(db_session)
    with patch.object(servicio, "registrar_caso", new=AsyncMock(side_effect=RuntimeError("base caída"))):
        r = await client.post("/api/quotes/c1/generate")
    assert r.status_code == 200 and r.json()["pdf_url"] == "/files/c1/x.pdf"   # el PDF sale aunque falle el registro
    assert await _casos(db_session) == []
    with patch.object(servicio, "registrar_caso", new=AsyncMock(side_effect=RuntimeError("base caída"))):
        assert (await client.post("/api/quotes/c1/regenerate")).status_code == 200
        assert (await client.post("/api/quotes/c1/validate")).status_code == 200


@pytest.mark.asyncio
async def test_borrar_el_presupuesto_borra_el_caso_y_su_carpeta(client, db_session, salida, docs_ok):
    await _quote(db_session)
    _plano(salida, "c1")
    await client.post("/api/quotes/c1/generate")
    assert (salida / "_casos" / "c1").is_dir()
    with patch("app.modules.agent.tools.drive_tool.delete_drive_file", new=AsyncMock(return_value=True)):
        r = await client.delete("/api/quotes/c1?keep_drive=true")
    assert r.status_code == 200
    assert await _casos(db_session) == []
    assert not (salida / "_casos" / "c1").exists() and not (salida / "c1").exists()


@pytest.mark.asyncio
async def test_con_poco_disco_guarda_los_datos_pero_no_copia_el_plano(client, db_session, salida, docs_ok, monkeypatch):
    monkeypatch.setattr(servicio, "_libre_mb", lambda _ruta: 100.0)   # el mínimo por defecto es 500
    await _quote(db_session)
    _plano(salida, "c1")
    assert (await client.post("/api/quotes/c1/generate")).status_code == 200
    [caso] = await _casos(db_session)
    a = caso.datos["archivos"][0]
    assert a["copiado"] is False and a["ruta"] is None and len(a["sha256"]) == 64
    assert not (salida / "_casos" / "c1").exists()
    assert caso.datos["brief"] == "Cocina con pileta"


@pytest.mark.asyncio
async def test_el_minimo_de_disco_sale_de_la_configuracion(client, db_session, salida, docs_ok, monkeypatch):
    monkeypatch.setattr(servicio, "_libre_mb", lambda _ruta: 100.0)
    monkeypatch.setattr(servicio.company_config, "datos_ia_min_libre_mb", lambda: 50.0)
    await _quote(db_session)
    _plano(salida, "c1")
    await client.post("/api/quotes/c1/generate")
    assert (await _casos(db_session))[0].datos["archivos"][0]["copiado"] is True


@pytest.mark.asyncio
async def test_si_el_plano_no_cambio_no_se_vuelve_a_copiar(client, db_session, salida, docs_ok):
    await _quote(db_session)
    _plano(salida, "c1")
    await client.post("/api/quotes/c1/generate")
    with patch.object(servicio.shutil, "copyfile") as copia:
        await client.post("/api/quotes/c1/regenerate")
    copia.assert_not_called()
    assert (await _casos(db_session))[0].datos["archivos"][0]["copiado"] is True


@pytest.mark.asyncio
async def test_un_presupuesto_sin_lectura_de_la_ia_queda_parcial(client, db_session, salida, docs_ok):
    await _quote(db_session, bd=_bd(dual_read_ai_original=None))
    await client.post("/api/quotes/c1/generate")
    assert (await _casos(db_session))[0].estado == "parcial"


@pytest.mark.asyncio
async def test_el_costo_y_los_tiempos_salen_de_token_usage_y_de_la_auditoria(client, db_session, salida, docs_ok):
    from app.modules.observability.models import AuditEvent
    await _quote(db_session)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    db_session.add_all([
        TokenUsage(quote_id="c1", cost_usd=0.4, origen="agente"),
        TokenUsage(quote_id="c1", cost_usd=0.6, origen="lectura_plano"),
        TokenUsage(quote_id="otro", cost_usd=9.0, origen="agente"),
        AuditEvent(id="e1", event_type="quote.created", source="router", quote_id="c1", actor="x", actor_kind="user",
                   summary="s", payload={}, created_at=t0),
        AuditEvent(id="e2", event_type="quote.context_confirmed", source="router", quote_id="c1", actor="x",
                   actor_kind="user", summary="s", payload={}, created_at=t0 + timedelta(minutes=3)),
        AuditEvent(id="e3", event_type="docs.generated", source="docs", quote_id="c1", actor="x", actor_kind="user",
                   summary="s", payload={}, created_at=t0 + timedelta(minutes=9)),
    ])
    await db_session.commit()
    await client.post("/api/quotes/c1/generate")
    d = (await _casos(db_session))[0].datos
    assert d["costo"]["total_usd"] == 1.0 and d["costo"]["por_origen"] == {"agente": 0.4, "lectura_plano": 0.6}
    assert d["tiempos"]["contexto_confirmado"].startswith("2026-12-01T10:03") and d["tiempos"]["primer_pdf"].startswith("2026-12-01T10:09")
    assert d["modelos"]["planos"] and d["modelos"]["agente"]


@pytest.mark.asyncio
async def test_el_barrido_registra_los_que_faltan_y_es_idempotente(client, db_session, db_engine, salida, monkeypatch):
    await _quote(db_session, "b1", QuoteStatus.VALIDATED, archivos=False)
    await _quote(db_session, "b2", QuoteStatus.SENT, archivos=False)
    await _quote(db_session, "b3", QuoteStatus.DRAFT, archivos=False)       # borrador: no entra
    r1 = await client.post("/api/admin/casos/barrer")
    assert r1.status_code == 200 and r1.json() == {"revisados": 2, "registrados": 2, "errores": 0}
    assert sorted(c.quote_id for c in await _casos(db_session)) == ["b1", "b2"]
    r2 = await client.post("/api/admin/casos/barrer")
    assert r2.json() == {"revisados": 0, "registrados": 0, "errores": 0}
    assert len(await _casos(db_session)) == 2                                # no duplicó


@pytest.mark.asyncio
async def test_el_barrido_vuelve_a_registrar_un_caso_mas_viejo_que_la_edicion(client, db_session, salida):
    await _quote(db_session, "b1", QuoteStatus.VALIDATED, archivos=False)
    await client.post("/api/admin/casos/barrer")
    q = (await db_session.execute(select(Quote).where(Quote.id == "b1"))).scalar_one()
    q.quote_breakdown = _bd(total_ars=555)
    q.updated_at = datetime.now(timezone.utc) + timedelta(hours=1)
    await db_session.commit()
    r = await client.post("/api/admin/casos/barrer")
    assert r.json()["registrados"] == 1
    assert (await _casos(db_session))[0].datos["calculo"]["total_ars"] == 555


@pytest.mark.asyncio
async def test_el_barrido_respeta_el_limite_y_un_error_no_frena_a_los_demas(client, db_session, salida):
    for i in range(3):
        await _quote(db_session, f"l{i}", QuoteStatus.VALIDATED, archivos=False)
    assert (await client.post("/api/admin/casos/barrer?limite=2")).json()["revisados"] == 2
    real = servicio.registrar_caso

    async def a_veces_falla(db, qid):
        if qid == "l0":
            raise RuntimeError("boom")
        return await real(db, qid)

    await _quote(db_session, "l9", QuoteStatus.VALIDATED, archivos=False)
    with patch.object(servicio, "registrar_caso", new=a_veces_falla):
        r = (await client.post("/api/admin/casos/barrer")).json()
    assert r["errores"] <= 1 and r["registrados"] >= 1


@pytest.mark.asyncio
async def test_dos_registros_a_la_vez_no_duplican_el_caso(db_engine, db_session, salida):
    """Varios workers: la clave primaria es quote_id; el segundo insert se reintenta como actualización."""
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    await _quote(db_session, "w1", QuoteStatus.VALIDATED, archivos=False)
    async with factory() as s1, factory() as s2:
        await servicio.registrar_caso(s1, "w1")
        await servicio.registrar_caso(s2, "w1")
    n = (await db_session.execute(select(func.count()).select_from(CasoIA))).scalar_one()
    assert n == 1


def test_config_min_libre_mb_por_defecto_y_valor_invalido(monkeypatch):
    from app.core import company_config as cc
    assert cc.datos_ia_min_libre_mb() == 500.0
    monkeypatch.setattr(cc, "get_config", lambda: {})
    assert cc.datos_ia_min_libre_mb() == 500.0
    monkeypatch.setattr(cc, "get_config", lambda: {"datos_ia": {"min_libre_mb": "mucho"}})
    assert cc.datos_ia_min_libre_mb() == 500.0
    monkeypatch.setattr(cc, "get_config", lambda: {"datos_ia": {"min_libre_mb": 1200}})
    assert cc.datos_ia_min_libre_mb() == 1200.0
