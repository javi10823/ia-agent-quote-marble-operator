"""CAPA 3b — con la medida MARCADA (UNANCHORED / DUDOSO / requires_human_review) guardada en el despiece:
¿se puede emitir? Modelo simulado; HTTP real; generate_documents/Drive son dobles."""
from __future__ import annotations

import json
import pathlib

import pytest

from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from tests.pedido_fixtures import guardar, quote, sector, tramo

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa3b_marcas.json"
_res: dict[str, dict] = {}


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


async def _sembrar_y_calcular(db_session, largo, status, conf, extra_dual=None):
    t = tramo("Mesada 1", largo, 0.6)
    t["largo_m"].update({"status": status, "confidence": conf})
    t2 = tramo("Mesada 2", 1.8, 0.6, "t2")
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [sector("s1", "cocina", "Cocina", [t, t2])])
    q.quote_breakdown["dual_read_result"].update(extra_dual or {})
    await guardar(db_session, [q])
    entrada = {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "Silestone Blanco Norte", "localidad": "Rosario",
               "pieces": [{"description": "Mesada 1", "largo": largo, "prof": 0.6}, {"description": "Mesada 2", "largo": 1.8, "prof": 0.6}],
               "colocacion": True, "plazo": "30 días"}
    return await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)


@pytest.mark.parametrize("nombre,largo,status,conf,extra,esperado", [
    ("C_24m_UNANCHORED_requires_human_review", 24.0, "UNANCHORED", 0.3, {"requires_human_review": True}, 422),  # DESPUÉS: el vigía pide confirmación
    ("G_2.40_DUDOSO_conf_0.3", 2.40, "DUDOSO", 0.3, {}, 200),   # la confianza baja SIGUE siendo informativa (decisión: no hay fatiga que justifique bloquear)
])
async def test_marcas_y_emision(client, db_session, db_engine, emisiones, mundo, nombre, largo, status, conf, extra, esperado):
    res = await _sembrar_y_calcular(db_session, largo, status, conf, extra)
    pz = await client.get("/api/quotes/raiz/pieces")
    r = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    pj = pz.json() if pz.status_code == 200 else {}
    _res[nombre] = {"calculo_ok": res.get("ok"), "pieces_endpoint": pz.status_code,
                    "marcas_visibles_en_pieces": [{k: p.get(k) for k in ("label", "needs_review", "review_reason", "status") if k in p}
                                                  for p in pj.get("pieces", [])][:3],
                    "PATCH_status_validated": r.status_code}
    assert r.status_code == esperado
