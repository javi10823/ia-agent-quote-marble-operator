"""CAPA 4 — camino TEXTO de punta a punta, con el modelo SIMULADO en el borde `text_parser.parse_measurements`
(mismo patrón que tests/test_emision_bloqueada.py:95). Corre de verdad: parse_brief_to_card → respaldar_piezas →
tarjeta de despiece → calculate_quote (guardado + vigía + validador) → PATCH /status y POST /validate.
Pregunta: cuando el modelo lee MAL el brief, ¿llega a emitirse un presupuesto con esa lectura?"""
from __future__ import annotations

import json
import pathlib

import pytest

from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine import text_parser as tp
from app.modules.quote_engine.text_parser import parse_brief_to_card
from tests.pedido_fixtures import guardar, quote, releer

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa4_texto_e2e.json"
_res: dict[str, dict] = {}
BRIEF = "Cliente Prueba, mesada 2,40 x 0,60 en silestone blanco norte"


@pytest.fixture(scope="module", autouse=True)
def _guardar():
    yield
    SALIDA.write_text(json.dumps(_res, ensure_ascii=False, indent=1, default=str))


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


@pytest.fixture
def emisiones(monkeypatch):
    llamadas: list[str] = []
    from app.modules.agent.tools import document_tool, drive_tool

    async def doble_generate(quote_id, data, *a, **k):
        llamadas.append("generate_documents")
        return {"ok": True, "pdf_url": "/files/x.pdf", "excel_url": "/files/x.xlsx", "pdf_path": None, "excel_path": None}

    async def doble_drive(*a, **k):
        return {"ok": False, "error": "doble"}

    monkeypatch.setattr(document_tool, "generate_documents", doble_generate)
    for n in ("upload_to_drive", "upload_single_file_to_drive", "delete_drive_file"):
        monkeypatch.setattr(drive_tool, n, doble_drive)
    return llamadas


async def _correr(nombre, db_session, db_engine, client, monkeypatch, piezas_del_modelo):
    async def _modelo(notes, material, project=""):
        return {"pieces": piezas_del_modelo}

    monkeypatch.setattr(tp, "parse_measurements", _modelo)
    card = await parse_brief_to_card(BRIEF, "Silestone Blanco Norte")
    out: dict = {"el_modelo_dijo": [(p["description"], p["largo"], p.get("prof")) for p in piezas_del_modelo],
                 "tarjeta_creada": card is not None}
    if card is not None:
        out["sin_medida"] = card.get("sin_medida")
        out["tramos"] = [(t["descripcion"], t["largo_m"]["valor"], t["ancho_m"]["valor"]) for s in card["sectores"] for t in s["tramos"]]
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [])
    if card is not None:
        q.quote_breakdown["dual_read_result"] = card
    await guardar(db_session, [q])
    pieces = [{"description": d, "largo": l, "prof": pr} for d, l, pr in out["el_modelo_dijo"]]
    res = await AgentService()._execute_tool(
        "calculate_quote", {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "Silestone Blanco Norte",
                            "localidad": "Rosario", "pieces": pieces, "colocacion": True, "plazo": "30 días"}, quote_id="raiz", db=db_session)
    bd = (await releer(db_engine, "raiz")).quote_breakdown or {}
    out["calculo_ok"] = res.get("ok")
    out["material_m2_guardado"] = bd.get("material_m2")
    out["total_usd_guardado"] = bd.get("total_usd")
    r1 = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    r2 = await client.post("/api/quotes/raiz/validate")
    out["PATCH_status_validated"] = r1.status_code
    out["POST_validate"] = r2.status_code
    out["detalle_bloqueo"] = r1.json().get("detail") if r1.status_code != 200 else None
    out["permite_emitir"] = r1.status_code == 200
    ra = await client.get("/api/quotes/raiz/calculation")
    out["alertas_vigia"] = [a["codigo"] for a in (ra.json().get("alertas") or [])] if ra.status_code == 200 else f"HTTP {ra.status_code}"
    out["generate_documents_llamado"] = "generate_documents" in emisiones_ref[0]
    _res[nombre] = out
    return out


emisiones_ref: list = [[]]


@pytest.fixture(autouse=True)
def _ref(emisiones):
    emisiones_ref[0] = emisiones


async def test_control_modelo_lee_bien(client, db_session, db_engine, mundo, monkeypatch):
    o = await _correr("CONTROL", db_session, db_engine, client, monkeypatch, [{"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}])
    assert o["tarjeta_creada"] and o["permite_emitir"]


# H6 CERRADO (fix/h6-sin-tarjeta): el respaldo que descarta todo ahora deja una tarjeta «falta la medida» y la emisión se frena.
# Texto histórico del hallazgo:
FAIL_OPEN = ("FAIL-OPEN: el respaldo contra el texto descarta la lectura mala, no queda tarjeta de despiece, el flujo cae al agente "
             "clásico y el calculate_quote de ese segundo llamado al modelo (aquí simulado con el MISMO error: peor caso correlacionado) "
             "no se ancla a nada. Mientras exista este camino, el test XFAIL; cuando se cierre pasará a XPASS(strict) y avisará.")


async def test_C_24m(client, db_session, db_engine, mundo, monkeypatch):
    o = await _correr("C_24m_texto_e2e", db_session, db_engine, client, monkeypatch, [{"description": "Mesada cocina", "largo": 24.0, "prof": 0.60}])
    assert not o["permite_emitir"], o


async def test_D_220(client, db_session, db_engine, mundo, monkeypatch):
    o = await _correr("D_2.20_texto_e2e", db_session, db_engine, client, monkeypatch, [{"description": "Mesada cocina", "largo": 2.20, "prof": 0.60}])
    assert not o["permite_emitir"], o


async def test_E_240_como_metros(client, db_session, db_engine, mundo, monkeypatch):
    o = await _correr("E_240_texto_e2e", db_session, db_engine, client, monkeypatch, [{"description": "Mesada cocina", "largo": 240.0, "prof": 60.0}])
    assert not o["permite_emitir"], o


async def test_A_isla_inventada_junto_con_la_mesada_buena(client, db_session, db_engine, mundo, monkeypatch):
    o = await _correr("A_isla_inventada_texto_e2e", db_session, db_engine, client, monkeypatch,
                      [{"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}, {"description": "Isla", "largo": 2.0, "prof": 1.0}])
    assert not o["permite_emitir"], o
