"""PR 2 · Errores comerciales críticos: el borrador se guarda, pero NO se emite (validar, generar, regenerar, enviar).

`generate_documents` y las subidas a Drive van con dobles que registran llamadas: si un endpoint emite, el doble lo
cuenta. Los esperados salen del pedido y de las reglas, no del código probado."""
import pytest

from app.models.quote import QuoteStatus
from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine import text_parser as tp
from app.modules.quote_engine.text_parser import parse_brief_to_card
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


class Emisiones:
    def __init__(self):
        self.llamadas: list[str] = []
        self.datos: list[dict] = []


@pytest.fixture
def emisiones(monkeypatch):
    reg = Emisiones()
    from app.modules.agent.tools import document_tool, drive_tool

    async def doble_generate(quote_id, data, *a, **k):
        reg.llamadas.append("generate_documents")
        reg.datos.append(data)
        return {"ok": True, "pdf_url": f"/files/{quote_id}.pdf", "excel_url": f"/files/{quote_id}.xlsx",
                "pdf_path": None, "excel_path": None}

    async def doble_drive(*a, **k):
        reg.llamadas.append("drive")
        return {"ok": False, "error": "doble"}

    monkeypatch.setattr(document_tool, "generate_documents", doble_generate)
    for nombre in ("upload_to_drive", "upload_single_file_to_drive", "delete_drive_file"):
        monkeypatch.setattr(drive_tool, nombre, doble_drive)
    return reg


async def _borrador(db_session, tramos=None, sectores=None, *, spa=None):
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM",
              sectores or [sector("s1", "cocina", "Cocina", tramos or [tramo("Mesada cocina", 2.6, 0.6)])])
    if spa:
        q.quote_breakdown["servicios_por_ambiente"] = spa
    await guardar(db_session, [q])


async def _calcular(db_session, **extra):
    entrada = {"client_name": "Javi test", "project": "Javi test - Rosario", "material": "Silestone Blanco Norte",
               "localidad": "Rosario", "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}],
               "colocacion": True, **extra}
    return await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)


async def _emitir(client, via):
    if via == "generate":
        return await client.post("/api/quotes/raiz/generate")
    if via == "validate":
        return await client.post("/api/quotes/raiz/validate")
    if via == "regenerate":
        return await client.post("/api/quotes/raiz/regenerate")
    return await client.patch("/api/quotes/raiz/status", json={"status": "validated"})


VIAS = ["generate", "validate", "regenerate", "status"]


@pytest.mark.parametrize("via", VIAS)
async def test_regrueso_sin_metros_guarda_borrador_pero_no_emite(client, db_session, db_engine, emisiones, via):
    await _borrador(db_session)
    res = await _calcular(db_session, regrueso=True)  # sin pieza de regrueso ni metros: el cálculo usa 1 ml por defecto
    assert res["ok"] is True  # el borrador se calcula y se guarda igual
    q = await releer(db_engine, "raiz")
    assert q.quote_breakdown["total_ars"] and q.quote_breakdown["regrueso_ml_sin_respaldo"] is True
    r = await _emitir(client, via)
    assert r.status_code == 422, r.text
    assert "1 ml" in str(r.json()["detail"])
    assert emisiones.llamadas == []
    assert (await releer(db_engine, "raiz")).status == QuoteStatus.DRAFT


async def test_regrueso_con_metros_declarados_si_emite(client, db_session, db_engine, emisiones):
    await _borrador(db_session)
    await _calcular(db_session, regrueso=True, regrueso_ml=2.6)
    r = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    assert r.status_code == 200, r.text


async def test_pieza_sin_medida_bloquea(client, db_session, db_engine, emisiones, monkeypatch):
    # extracción sintética: el modelo contesta «como producción» (inventa un vanitory); el texto no lo respalda
    async def _modelo(notes, material, project=""):
        return {"pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6},
                           {"description": "Vanitory", "largo": 0.6, "prof": 0.5}]}

    monkeypatch.setattr(tp, "parse_measurements", _modelo)
    card = await parse_brief_to_card("mesada 2,60 x 0,60 y vanitory en el mismo", "Silestone")
    assert card["sin_medida"] == ["Vanitory"]
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [])
    q.quote_breakdown["dual_read_result"] = card
    await guardar(db_session, [q])
    assert (await _calcular(db_session))["ok"] is True  # el borrador se guarda
    assert (await releer(db_engine, "raiz")).quote_breakdown["total_ars"]
    for via in VIAS:
        r = await _emitir(client, via)
        assert r.status_code == 422, (via, r.text)
        assert "Vanitory" in str(r.json()["detail"])
    assert emisiones.llamadas == []


async def test_x12_perdido_bloquea(client, db_session, db_engine, emisiones, monkeypatch):
    t = tramo("Mesada cocina", 2.6, 0.6)
    t["quantity"] = 12
    await _borrador(db_session, [t], spa={"cocina": {"pileta": "Empotrada", "anafe": "Sí"}})

    def falla(*a, **k):
        raise RuntimeError("se perdió el ×12")

    monkeypatch.setattr(cr, "aplicar_servicios_a_inputs", falla)  # no se depende de un WARNING: el control mira el resultado
    res = await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=1, anafe=True,
                          pieces=[{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6, "quantity": 12}])
    assert res["ok"] is True
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert {m["description"]: m["quantity"] for m in bd["mo_items"]}["Agujero y pegado pileta"] == 1  # borrador con 1
    for via in VIAS:
        r = await _emitir(client, via)
        assert r.status_code == 422, (via, r.text)
        assert "12" in str(r.json()["detail"])
    assert emisiones.llamadas == []


async def test_advertencia_no_bloquea(client, db_session, db_engine, emisiones):
    from sqlalchemy import update

    from app.models.quote import Quote
    from app.modules.agent.tools.validation_tool import validate_despiece

    await _borrador(db_session)
    await _calcular(db_session)
    bd = dict((await releer(db_engine, "raiz")).quote_breakdown)
    # un renglón heredado sin base_price: el validador solo AVISA («IVA no verificado»), no es un error comercial
    bd["mo_items"] = [{**m, "base_price": None} if i == 0 else m for i, m in enumerate(bd["mo_items"])]
    await db_session.execute(update(Quote).where(Quote.id == "raiz").values(quote_breakdown=bd))
    await db_session.commit()
    previo = validate_despiece((await releer(db_engine, "raiz")).quote_breakdown)
    assert previo.warnings and not previo.errors, (previo.warnings, previo.errors)  # el caso de prueba tiene aviso y ningún error
    assert (await client.patch("/api/quotes/raiz/status", json={"status": "validated"})).status_code == 200
    r = await client.post("/api/quotes/raiz/generate")
    assert r.status_code == 200, r.text
    assert emisiones.llamadas.count("generate_documents") == 1


async def test_cambiar_respuesta_despues_de_calcular_invalida(client, db_session, db_engine, emisiones):
    await _borrador(db_session)
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": [
        {"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": "No", "borde": "No lleva"}}]})
    assert r.status_code == 200, r.text
    await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=1)
    assert any("pegado pileta" in m["description"] for m in (await releer(db_engine, "raiz")).quote_breakdown["mo_items"])
    # el operador cambia la respuesta DESPUÉS de calcular
    r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "cocina", "respuestas": {"pileta": "No lleva"}}]})
    assert r.status_code == 200, r.text
    q = await releer(db_engine, "raiz")
    assert q.quote_breakdown["servicios_por_ambiente"]["cocina"]["pileta"] == "No lleva"  # la respuesta nueva quedó guardada
    assert q.quote_breakdown["calculo_desactualizado"] is True and q.status == QuoteStatus.DRAFT
    r = await client.post("/api/quotes/raiz/generate")
    assert r.status_code == 422, r.text
    assert emisiones.llamadas == []
    # recalcular: la marca se borra sola y el documento sale SIN la pileta que ya no lleva
    await _calcular(db_session)
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert "calculo_desactualizado" not in bd
    r = await client.post("/api/quotes/raiz/generate")
    assert r.status_code == 200, r.text
    assert emisiones.llamadas.count("generate_documents") == 1
    assert not any("pegado pileta" in m["description"].lower() for m in emisiones.datos[0]["mo_items"])


async def test_cambiar_la_localidad_despues_de_calcular_invalida(client, db_session, db_engine, emisiones):
    await _borrador(db_session)
    await _calcular(db_session)
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"localidad": "Funes"}})
    assert r.status_code == 200, r.text
    assert (await releer(db_engine, "raiz")).quote_breakdown["calculo_desactualizado"] is True
    assert (await client.post("/api/quotes/raiz/validate")).status_code == 422
    assert emisiones.llamadas == []


async def test_cargar_medida_invalida(client, db_session, db_engine, emisiones):
    q = quote("raiz", "bano", 1, 0, "SILESTONE BLANCO NORTE 20MM", [sector("s1", "bano", "Baño", [tramo("Mesada baño", 1.2, 0.5)], sin_medida=["Vanitory"])])
    await guardar(db_session, [q])
    await _calcular(db_session, pieces=[{"description": "Mesada baño", "largo": 1.2, "prof": 0.5}])
    r = await client.post("/api/quotes/raiz/pedido/ambientes/bano/medidas", json={"descripcion": "Vanitory", "largo_mm": 1200, "ancho_mm": 550})
    assert r.status_code == 200, r.text
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd["calculo_desactualizado"] is True  # entró una pieza nueva: el importe calculado ya no la tiene
    assert (await client.post("/api/quotes/raiz/validate")).status_code == 422
    assert emisiones.llamadas == []


async def test_el_agente_no_emite_con_el_guardado_roto(client, db_session, db_engine, emisiones):
    """generate_documents del chat valida el desglose GUARDADO, no el que manda el modelo."""
    await _borrador(db_session)
    await _calcular(db_session, regrueso=True)  # 1 ml por defecto, guardado
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    payload = {k: v for k, v in bd.items() if k not in ("regrueso_ml_sin_respaldo",)}  # el modelo manda el desglose «limpio»
    res = await AgentService()._execute_tool("generate_documents", {"quotes": [payload]}, quote_id="raiz", db=db_session)
    assert res.get("ok") is False, res
    assert "1 ml" in res["error"]
    assert emisiones.llamadas == []
