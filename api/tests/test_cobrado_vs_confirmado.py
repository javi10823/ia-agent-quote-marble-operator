"""Lo cobrado contra el despiece confirmado (vigía COBRADO_DISTINTO).

Flujo real: `[DUAL_READ_CONFIRMED]` guarda `verified_measurements` (sin modelo) y `calculate_quote` es la herramienta
que usa el chat, con las piezas como las podría armar el modelo."""
import copy
import json

import pytest

from app.core import company_config
from app.models.quote import QuoteStatus
from app.modules.agent.agent import AgentService
from app.modules.agent.router import _extract_calc_pieces_from_dual_read as piezas_del_despiece
from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine import cobrado_vs_confirmado as cvc
from app.modules.quote_engine.text_parser import parsed_pieces_to_card
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo


@pytest.fixture(autouse=True)
def _sin_modelo(monkeypatch):
    """La confirmación guarda el despiece y después el turno sigue al modelo: acá no sale ninguna llamada."""
    from anthropic.resources.messages import AsyncMessages

    def cortar(*a, **k):
        raise RuntimeError("sin modelo en este test")

    monkeypatch.setattr(AsyncMessages, "stream", cortar)
    monkeypatch.setattr(AsyncMessages, "create", cortar)


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


def zocalo(lado, ml, alto=0.05, **kw):
    return {"lado": lado, "ml": ml, "alto_m": alto, "status": "CONFIRMADO", **kw}


def cocina(*tramos):
    return {"source": "DUAL", "sectores": [sector("cocina", "cocina", "Cocina", list(tramos))]}


def mesada(zocalos=(), frentin=(), regrueso=(), desc="Mesada cocina", largo=2.0, ancho=0.6, tid="t1"):
    t = tramo(desc, largo, ancho, tid)
    t.update(zocalos=list(zocalos), frentin=list(frentin), regrueso=list(regrueso))
    return t


BASE = cocina(mesada([zocalo("trasero", 2.0), zocalo("lateral", 0.6)]))


def p(desc, largo, prof, **kw):
    return {"description": desc, "largo": largo, "prof": prof, **kw}


FIEL = [p("Mesada", 2.0, 0.6), p("Zócalo trasero", 2.0, 0.05), p("Zócalo lateral", 0.6, 0.05)]


async def confirmar(db_session, db_engine, dual):
    await guardar(db_session, [quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [],
                                     extra_bd={"dual_read_result": copy.deepcopy(dual)})])
    try:
        async for _ in AgentService().stream_chat(
                quote_id="raiz", messages=[], user_message="[DUAL_READ_CONFIRMED]" + json.dumps(dual),
                plan_bytes=None, plan_filename=None, db=db_session):
            pass
    except Exception:  # después de guardar sigue el modelo, que no está en tests
        pass
    await db_session.commit()
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd.get("verified_measurements"), "la confirmación no guardó el despiece"
    return bd


async def calcular(db_session, db_engine, piezas, **extra):
    entrada = {"client_name": "Cliente", "project": "Obra", "material": "Silestone Blanco Norte", "localidad": "Rosario",
               "colocacion": True, "plazo": "30 días", "pieces": copy.deepcopy(piezas), **extra}
    res = await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)
    assert res.get("ok"), res
    await db_session.commit()
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd["piece_details"]
    return bd


def avisos(bd):
    return [e for e in errores_que_bloquean_emision(bd) if "Revisá:" in e and ("confirm" in e)]


async def flujo(db_session, db_engine, dual, piezas, **extra):
    await confirmar(db_session, db_engine, dual)
    bd = await calcular(db_session, db_engine, piezas, **extra)
    assert bd.get("verified_measurements")
    return bd


# ── transformaciones legítimas: sin aviso ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("piezas", [
    FIEL,
    [p("Zócalo lat.", 0.05, 0.6), p("Zoc", 0.05, 2.0), p("Otra forma de llamarla", 0.6, 2.0)],          # lados dados vuelta
    [p("Mesada", 2.004, 0.595), p("Zócalo trasero", 1.995, 0.05), p("Zócalo lateral", 0.6, 0.05)],        # redondeos < 1 cm
    [p("Mesada", 2.0, 0.6), p("Zócalo", 1.2, 0.05), p("Zócalo", 0.8, 0.05), p("Zócalo lat", 0.6, 0.05)],  # zócalo partido
    [p("Mesada", 2.0, 0.6), p("Zócalo corrido", 2.6, 0.05)],                                              # zócalos unidos
    FIEL + [p("Repisa agregada después", 1.0, 0.3), p("Zócalo extra", 1.0, 0.05)],                        # agregadas
], ids=["fiel", "rotadas", "tolerancia", "partido", "unido", "agregadas"])
async def test_sin_aviso(db_session, db_engine, piezas):
    bd = await flujo(db_session, db_engine, BASE, piezas)
    assert avisos(bd) == []


async def test_piezas_iguales_agrupadas_con_cantidad(db_session, db_engine):
    dual = cocina(mesada(tid="t1", desc="Mesada A"), mesada(tid="t2", desc="Mesada A"), mesada(tid="t3", desc="Mesada A"))
    bd = await flujo(db_session, db_engine, dual, [p("Mesada A", 2.0, 0.6)] * 3)
    assert bd["piece_details"][0]["quantity"] == 3 and avisos(bd) == []


async def test_edificio_desde_texto_con_cantidades(db_session, db_engine):
    dual = parsed_pieces_to_card({"pieces": [
        {"description": "M1 mesada", "largo": 1.92, "prof": 0.6, "quantity": 4},
        {"description": "Zócalo trasero", "largo": 1.92, "alto": 0.1, "quantity": 4}]}, "Silestone Blanco Norte")
    bd = await flujo(db_session, db_engine, dual, piezas_del_despiece(dual), is_edificio=True)
    assert avisos(bd) == []


async def test_planilla_con_m2_del_comitente(db_session, db_engine):
    dual = cocina(mesada([zocalo("trasero", 2.0)]))
    bd = await flujo(db_session, db_engine, dual, [p("ME-01", 2.0, 0.6, m2_override=1.3)], is_edificio=True)
    assert avisos(bd) == []


async def test_planilla_que_cobra_menos_si_avisa(db_session, db_engine):
    bd = await flujo(db_session, db_engine, cocina(mesada(largo=3.0)), [p("ME-01", 3.0, 0.6, m2_override=1.0)])
    assert any("suman 1,80 m²" in a for a in avisos(bd))


@pytest.mark.parametrize("suma", [True, False])
async def test_faldon_y_regrueso(db_session, db_engine, monkeypatch, suma):
    original = company_config.get
    monkeypatch.setattr("app.modules.quote_engine.calculator.cfg", lambda k, d=None: suma if k == "frentin.suma_material" else original(k, d))
    dual = cocina(mesada(frentin=[{"lado": "frente", "ml": 2.0, "alto_m": 0.1}]))
    bd = await flujo(db_session, db_engine, dual, piezas_del_despiece(dual))
    assert avisos(bd) == []


async def test_faldon_perdido_o_corto(db_session, db_engine):
    dual = cocina(mesada(frentin=[{"lado": "frente", "ml": 2.0, "alto_m": 0.1}]))
    bd = await flujo(db_session, db_engine, dual, [p("Mesada", 2.0, 0.6)])
    assert any("2,00 m de faldón/frentín y se cobran 0,00" in a for a in avisos(bd))


async def test_regrueso_confirmado(db_session, db_engine):
    dual = cocina(mesada(regrueso=[{"lado": "frente", "ml": 2.0, "alto_m": 0.05}]))
    bd = await flujo(db_session, db_engine, dual, [p("Mesada", 2.0, 0.6)], regrueso=True, regrueso_ml=2.0)
    assert avisos(bd) == []
    bd = await calcular(db_session, db_engine, [p("Mesada", 2.0, 0.6)])
    assert any("de regrueso y se cobran 0,00" in a for a in avisos(bd))


async def test_alzada_y_patas_derivadas(db_session, db_engine):
    pata = tramo("Pata frontal isla", 1.6, 0.9, "d2")
    pata.update(_derived=True, _derived_kind="isla_pata")
    isla = tramo("Isla", 1.6, 0.8, "t2")
    dual = {**cocina(mesada()), "alzada": True, "alzada_alto_m": 0.6}
    dual["sectores"].append(sector("isla", "isla", "Isla", [isla, pata]))
    confirmado = (await confirmar(db_session, db_engine, dual))["verified_measurements"]
    [alzada] = [t for t in confirmado["sectores"][0]["tramos"] if t.get("_derived_kind") == "alzada"]
    largo = alzada["largo_m"]["valor"]
    resto = [p("Mesada", 2.0, 0.6), p("Isla", 1.6, 0.8)]
    bd = await calcular(db_session, db_engine, resto + [p("Alzada lado A", largo - 0.6, 0.6), p("Alzada lado B", 0.6, 0.6),
                                                       p("Pata", 0.9, 1.6)])
    assert avisos(bd) == []
    bd = await calcular(db_session, db_engine, resto)
    assert any("Alzada cocina" in a for a in avisos(bd)) and any("Pata frontal isla" in a for a in avisos(bd))


# ── lo que tiene que avisar ──────────────────────────────────────────────────────────────────────────────
async def test_zocalo_perdido(db_session, db_engine):
    bd = await flujo(db_session, db_engine, BASE, FIEL[:2])
    assert avisos(bd) == ["Revisá: “Zócalo lateral de Mesada cocina” (0,60 × 0,05 m) está en el despiece confirmado y no se está "
                          "cobrando. Recalculá, o confirmá que se cobra así antes de emitir."]


async def test_perdida_no_la_tapa_una_pieza_agregada(db_session, db_engine):
    bd = await flujo(db_session, db_engine, BASE, FIEL[:2] + [p("Zócalo nuevo", 1.1, 0.05)])
    assert any("Zócalo lateral" in a for a in avisos(bd))


async def test_medida_cambiada_y_cantidad_menor(db_session, db_engine):
    bd = await flujo(db_session, db_engine, BASE, [p("Mesada", 1.8, 0.6)] + FIEL[1:])
    assert any("se confirmó de 2,00 × 0,60 m y se está cobrando 1,80 × 0,60 m" in a for a in avisos(bd))
    dual = cocina(mesada(tid="t1"), mesada(tid="t2"), mesada(tid="t3"))
    await db_session.delete(await db_session.get(type(await releer(db_engine, "raiz")), "raiz"))
    await db_session.commit()
    bd = await flujo(db_session, db_engine, dual, [p("Mesada cocina", 2.0, 0.6, quantity=2)])
    assert any("confirmaste 3 y se cobran 2" in a for a in avisos(bd))


async def test_alto_de_zocalo_cambiado(db_session, db_engine):
    bd = await flujo(db_session, db_engine, BASE, [FIEL[0], p("Zócalo trasero", 2.0, 0.1), FIEL[2]])
    assert any("se está cobrando 2,00 × 0,10 m" in a for a in avisos(bd))


async def test_confirmar_y_vencimiento(client, db_session, db_engine):
    await flujo(db_session, db_engine, BASE, FIEL[:2])
    db_session.expire_all()

    async def abiertas():
        r = await client.get("/api/quotes/raiz/calculation")
        return [a for a in r.json()["alertas"] if a["codigo"] == "COBRADO_DISTINTO"]

    [a] = await abiertas()
    assert a["severidad"] == "confirmar" and not a["confirmada"]
    piezas = (await client.get("/api/quotes/raiz/pieces")).json()["alertas"]
    assert any(x["clave"] == a["clave"] for x in piezas)
    r = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    assert r.status_code >= 400 and "no se está cobrando" in r.text
    assert (await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": [a["clave"]]})).status_code == 200
    assert (await abiertas())[0]["confirmada"]
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert avisos(bd) == []
    # la confirmación es de ESA diferencia: si cambia (se cobra de otra medida), hay que confirmar de nuevo
    bd = copy.deepcopy(bd)
    bd["piece_details"].append({"description": "Zócalo lateral", "largo": 0.4, "dim2": 0.05, "quantity": 1})
    [nuevo] = avisos(bd)
    assert "se está cobrando 0,40 × 0,05 m" in nuevo


async def test_enviado_sin_confirmado_solo_productos_y_vigia_apagado(client, db_session, db_engine, monkeypatch):
    bd = await flujo(db_session, db_engine, BASE, FIEL[:2])
    assert errores_que_bloquean_emision(bd, enviado=True) == []
    assert avisos({k: v for k, v in bd.items() if k != "verified_measurements"}) == []
    assert cvc.diferencias({**bd, "_quote_mode": "products_only"}) == []
    q = await db_session.get(type(await releer(db_engine, "raiz")), "raiz")
    q.status = QuoteStatus.SENT
    await db_session.commit()
    r = await client.get("/api/quotes/raiz/calculation")
    assert [a for a in r.json()["alertas"] if a["codigo"] == "COBRADO_DISTINTO"] == []
    monkeypatch.setattr(company_config, "vigia_activo", lambda: False)
    assert avisos(bd) == []


async def test_severidad_configurable_y_falla_sin_bloquear(db_session, db_engine, monkeypatch, caplog):
    bd = await flujo(db_session, db_engine, BASE, FIEL[:2])
    with monkeypatch.context() as m:
        original = company_config.get
        m.setattr(company_config, "get", lambda k, d=None: {"COBRADO_DISTINTO": "info"} if k == "vigia.severidad" else original(k, d))
        assert avisos(bd) == []
    monkeypatch.setattr(cvc, "diferencias", lambda _bd: 1 / 0)
    assert avisos(bd) == []
    assert "no se pudo comparar" in caplog.text


# ── ediciones posteriores a la confirmación ──────────────────────────────────────────────────────────────
async def test_opciones_recotizar_y_reabrir_no_avisan(client, db_session, db_engine):
    await flujo(db_session, db_engine, BASE, FIEL)
    db_session.expire_all()
    r = await client.patch("/api/quotes/raiz/options", json={"anafe": True, "regrueso_ml": 2.0})
    assert r.status_code == 200, r.text
    assert avisos((await releer(db_engine, "raiz")).quote_breakdown) == []
    r = await client.post("/api/quotes/raiz/derive-material", json={"material": "Granito Gris Mara"})
    assert r.status_code == 200, r.text
    hijo = (await releer(db_engine, r.json()["quote_id"])).quote_breakdown
    assert avisos(hijo) == []
    r = await client.post("/api/quotes/raiz/reopen-measurements")
    assert r.status_code == 200, r.text
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert "verified_measurements" not in bd and avisos(bd) == []


async def test_editar_una_pieza_despues_de_confirmar_no_avisa(client, db_session, db_engine):
    await flujo(db_session, db_engine, BASE, FIEL)
    db_session.expire_all()
    r = await client.patch("/api/quotes/raiz/pieces/t1", json={"width_mm": 2500})
    assert r.status_code == 200, r.text
    assert not [a for a in r.json()["alertas"] if a["codigo"] == "COBRADO_DISTINTO"]
    assert "verified_measurements" not in (await releer(db_engine, "raiz")).quote_breakdown
