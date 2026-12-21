"""Anomalías del vigía que piden confirmación humana antes de emitir (severidad «confirmar») y la compuerta única.

Esperados escritos a mano desde el pedido del dueño, no desde la salida del código:
- 24 m en una cocina (rango de la config: largo máx. 5,5 m; ver catalog/config.json `vigia`) NO se emite hasta que el operador lo confirme.
- Una medida normal, o una alerta solo informativa (m² del ambiente), NO frena nada.
- La misma regla vale en TODAS las vías: estado, validar, regenerar, generar y la herramienta `update_quote` del chat.
- Si la medida cambia después de confirmar, la confirmación ya no vale."""
import pytest

from app.models.quote import QuoteStatus
from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.vigia import anomalias_para_emitir
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo

VIAS = ["status", "validate", "regenerate", "generate"]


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


async def _via(client, via):
    return await {"status": lambda: client.patch("/api/quotes/raiz/status", json={"status": "validated"}),
            "validate": lambda: client.post("/api/quotes/raiz/validate"),
            "regenerate": lambda: client.post("/api/quotes/raiz/regenerate"),
            "generate": lambda: client.post("/api/quotes/raiz/generate")}[via]()


async def _abiertas(client):
    r = await client.get("/api/quotes/raiz/calculation")
    return [a for a in r.json()["alertas"] if a["severidad"] == "confirmar"]


def _detalle(r):
    d = r.json()["detail"]
    return " ".join(d) if isinstance(d, list) else str(d)


# ── severidad (configurable) ─────────────────────────────────────────────────────────────────────────────
def test_severidad_por_defecto_y_override_por_config(monkeypatch):
    from app.core import company_config as cc

    monkeypatch.setattr(cc, "get", lambda k, d=None: d)  # sin config guardada: valen los de siempre
    assert [cc.vigia_severidad(c) for c in ("LARGO_PIEZA", "PLACA", "AMBIENTE_M2", "PROFUNDIDAD", "PRECIO_CATALOGO", "OTRO")] == [
        "confirmar", "confirmar", "info", "info", "info", "info"]
    monkeypatch.setattr(cc, "get", lambda k, d=None: {"LARGO_PIEZA": "info", "PLACA": "basura", "AMBIENTE_M2": "confirmar"} if k == "vigia.severidad" else d)
    assert cc.vigia_severidad("LARGO_PIEZA") == "info" and cc.vigia_severidad("AMBIENTE_M2") == "confirmar"
    assert cc.vigia_severidad("PLACA") == "confirmar"  # valor inválido → el de siempre


# ── 24 m: no se emite por NINGUNA vía hasta confirmar ───────────────────────────────────────────────────
@pytest.mark.parametrize("via", VIAS)
async def test_24_metros_no_se_emite_sin_confirmar_en_ninguna_via(client, db_session, db_engine, emisiones, via):
    await _armar(db_session, [24.0, 1.8])
    r = await _via(client, via)
    assert r.status_code == 422, (via, r.text)
    assert "mide 24,00 m de largo" in _detalle(r) and "Confirmá la medida antes de emitir" in _detalle(r)
    assert emisiones == [] and (await releer(db_engine, "raiz")).status == QuoteStatus.DRAFT


@pytest.mark.parametrize("via", VIAS)
async def test_confirmada_la_anomalia_se_emite_por_todas_las_vias(client, db_session, db_engine, emisiones, via):
    await _armar(db_session, [24.0, 1.8])
    claves = [a["clave"] for a in await _abiertas(client)]
    assert sorted(a.split("|")[0] for a in claves) == ["LARGO_PIEZA", "PLACA"]
    r = await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": claves})
    assert r.status_code == 200, r.text
    r = await _via(client, via)
    assert r.status_code == 200, (via, r.text)


async def test_si_la_medida_cambia_la_confirmacion_no_vale(client, db_session, db_engine, emisiones):
    await _armar(db_session, [24.0, 1.8])
    claves = [a["clave"] for a in await _abiertas(client)]
    await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": claves})
    assert (await _via(client, "status")).status_code == 200
    await client.patch("/api/quotes/raiz/status", json={"status": "draft"})
    # el despiece cambia a 25 m (sigue siendo raro): otra clave → hay que confirmar de nuevo
    from sqlalchemy import update

    from app.models.quote import Quote

    bd = dict((await releer(db_engine, "raiz")).quote_breakdown)
    dr = {**bd["dual_read_result"]}
    dr["sectores"] = [{**dr["sectores"][0], "tramos": [{**t, "largo_m": {"valor": 25.0, "status": "CONFIRMADO"}} if t["id"] == "t1" else t
                                                      for t in dr["sectores"][0]["tramos"]]}]
    await db_session.execute(update(Quote).where(Quote.id == "raiz").values(quote_breakdown={**bd, "dual_read_result": dr}))
    await db_session.commit()
    q = await releer(db_engine, "raiz")
    assert anomalias_para_emitir(q.quote_breakdown)  # las claves viejas (24 m) no sirven para 25 m
    assert (await _via(client, "validate")).status_code == 422


async def test_confirmar_una_clave_que_no_esta_abierta_se_rechaza(client, db_session, db_engine, emisiones):
    await _armar(db_session, [2.4, 1.8])  # cocina típica, sin anomalías
    r = await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": ["LARGO_PIEZA||99.0"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "anomalia_no_abierta"


# ── los casos legítimos no se bloquean ───────────────────────────────────────────────────────────────────
async def test_cocina_tipica_sin_alertas_se_emite_sin_confirmar(client, db_session, db_engine, emisiones):
    await _armar(db_session, [2.4, 1.8])
    assert await _abiertas(client) == []
    assert (await _via(client, "status")).status_code == 200


async def test_alerta_informativa_no_bloquea(client, db_session, db_engine, emisiones):
    """Una mesada única 2,40 × 0,60 (1,44 m²) dispara AMBIENTE_M2 («info»): se muestra, no frena."""
    await _armar(db_session, [2.4])
    r = await client.get("/api/quotes/raiz/calculation")
    assert [(a["codigo"], a["severidad"]) for a in r.json()["alertas"]] == [("AMBIENTE_M2", "info")]
    assert (await _via(client, "status")).status_code == 200


async def test_vigia_apagado_no_bloquea(client, db_session, db_engine, emisiones, monkeypatch):
    from app.core import company_config as cc

    monkeypatch.setattr(cc, "vigia_activo", lambda: False)
    await _armar(db_session, [24.0, 1.8])
    assert (await _via(client, "status")).status_code == 200


async def test_severidad_info_por_config_deja_pasar_el_24(client, db_session, db_engine, emisiones, monkeypatch):
    from app.core import company_config as cc

    real = cc.get
    monkeypatch.setattr(cc, "get", lambda k, d=None: {"LARGO_PIEZA": "info", "PLACA": "info"} if k == "vigia.severidad" else real(k, d))
    await _armar(db_session, [24.0, 1.8])
    assert (await _via(client, "status")).status_code == 200


# ── cada alerta dice si ya está confirmada (para que la pantalla no la muestre como pendiente) ───────────
async def test_las_alertas_traen_confirmada_y_cambia_al_confirmar(client, db_session, db_engine, emisiones):
    await _armar(db_session, [24.0, 1.8])
    for ruta in ("/api/quotes/raiz/calculation", "/api/quotes/raiz/pieces"):
        alertas = (await client.get(ruta)).json()["alertas"]
        conf = [a for a in alertas if a["severidad"] == "confirmar"]
        assert sorted(a["codigo"] for a in conf) == ["LARGO_PIEZA", "PLACA"], ruta
        assert all(a["confirmada"] is False for a in alertas), ruta        # nada confirmado todavía
    claves = [a["clave"] for a in await _abiertas(client)]
    assert (await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": claves})).status_code == 200
    for ruta in ("/api/quotes/raiz/calculation", "/api/quotes/raiz/pieces"):
        alertas = (await client.get(ruta)).json()["alertas"]
        assert {a["codigo"]: a["confirmada"] for a in alertas if a["severidad"] == "confirmar"} == {"LARGO_PIEZA": True, "PLACA": True}, ruta


async def test_una_alerta_informativa_nunca_figura_como_confirmada(client, db_session, db_engine, emisiones):
    await _armar(db_session, [2.4])  # dispara solo AMBIENTE_M2 (info)
    (a,) = (await client.get("/api/quotes/raiz/calculation")).json()["alertas"]
    assert (a["severidad"], a["confirmada"]) == ("info", False)


async def test_confirmada_vuelve_a_falso_si_cambia_la_medida(client, db_session, db_engine, emisiones):
    from sqlalchemy import update

    from app.models.quote import Quote

    await _armar(db_session, [24.0, 1.8])
    claves = [a["clave"] for a in await _abiertas(client)]
    await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": claves})
    bd = dict((await releer(db_engine, "raiz")).quote_breakdown)
    dr = {**bd["dual_read_result"]}
    dr["sectores"] = [{**dr["sectores"][0], "tramos": [{**t, "largo_m": {"valor": 25.0, "status": "CONFIRMADO"}} if t["id"] == "t1" else t
                                                      for t in dr["sectores"][0]["tramos"]]}]
    await db_session.execute(update(Quote).where(Quote.id == "raiz").values(quote_breakdown={**bd, "dual_read_result": dr}))
    await db_session.commit()
    alertas = (await client.get("/api/quotes/raiz/calculation")).json()["alertas"]
    assert {a["codigo"]: a["confirmada"] for a in alertas if a["severidad"] == "confirmar"} == {"LARGO_PIEZA": False, "PLACA": False}


async def test_confirmar_deja_registro_de_que_se_confirmo_y_cuando(client, db_session, db_engine, emisiones):
    await _armar(db_session, [24.0, 1.8])
    claves = [a["clave"] for a in await _abiertas(client)]
    await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": claves})
    det = (await releer(db_engine, "raiz")).quote_breakdown["anomalias_confirmadas_detalle"]
    assert sorted(det) == sorted(claves)
    por_codigo = {v["codigo"]: v for v in det.values()}
    assert por_codigo["LARGO_PIEZA"]["valor"] == 24.0 and por_codigo["LARGO_PIEZA"]["fecha"] and por_codigo["LARGO_PIEZA"]["pieza_id"]
