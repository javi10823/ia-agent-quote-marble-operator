"""H5: `update_quote` con status validated/sent pasa por la misma compuerta que PATCH /status.
Antes la herramienta del chat escribía el estado directo y se saltaba errores críticos y anomalías sin confirmar."""
import pytest

from app.models.quote import QuoteStatus
from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo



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


async def _armar(db_session, largos):
    """Despiece guardado + cálculo con las mismas medidas (cocina típica: todas las mesadas de 0,60 m de fondo)."""
    ts = [tramo(f"Mesada {i + 1}", l, 0.6, f"t{i + 1}") for i, l in enumerate(largos)]
    await guardar(db_session, [quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [sector("s1", "cocina", "Cocina", ts)])])
    entrada = {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "Silestone Blanco Norte", "localidad": "Rosario",
               "pieces": [{"description": f"Mesada {i + 1}", "largo": l, "prof": 0.6} for i, l in enumerate(largos)],
               "colocacion": True, "plazo": "30 días"}
    return await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)



async def test_update_quote_status_sent_con_anomalia_abierta_se_rechaza(client, db_session, db_engine, emisiones):
    await _armar(db_session, [24.0, 1.8])
    r = await AgentService()._execute_tool("update_quote", {"quote_id": "raiz", "updates": {"status": "sent"}}, quote_id="raiz", db=db_session)
    assert r["ok"] is False and "mide 24,00 m de largo" in r["error"]
    assert (await releer(db_engine, "raiz")).status == QuoteStatus.DRAFT


async def test_update_quote_status_sent_con_error_critico_se_rechaza(client, db_session, db_engine, emisiones):
    await guardar(db_session, [quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [sector("s1", "cocina", "Cocina", [tramo("Mesada cocina", 2.6, 0.6)])])])
    entrada = {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "Silestone Blanco Norte", "localidad": "Rosario",
               "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}], "colocacion": True, "plazo": "30 días", "regrueso": True}
    await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)  # regrueso sin metros
    r = await AgentService()._execute_tool("update_quote", {"quote_id": "raiz", "updates": {"status": "sent"}}, quote_id="raiz", db=db_session)
    assert r["ok"] is False and "1 ml por defecto" in r["error"]
    assert (await releer(db_engine, "raiz")).status == QuoteStatus.DRAFT


async def test_update_quote_status_sent_sin_problemas_sigue_andando(client, db_session, db_engine, emisiones):
    await _armar(db_session, [2.4, 1.8])
    r = await AgentService()._execute_tool("update_quote", {"quote_id": "raiz", "updates": {"status": "sent"}}, quote_id="raiz", db=db_session)
    assert r["ok"] is True and (await releer(db_engine, "raiz")).status == QuoteStatus.SENT


async def test_update_quote_otros_campos_no_pasan_por_la_compuerta(client, db_session, db_engine, emisiones):
    await _armar(db_session, [24.0, 1.8])
    r = await AgentService()._execute_tool("update_quote", {"quote_id": "raiz", "updates": {"project": "Obra Nueva"}}, quote_id="raiz", db=db_session)
    assert r["ok"] is True
