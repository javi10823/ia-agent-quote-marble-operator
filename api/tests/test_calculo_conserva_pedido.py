"""Calcular un presupuesto del pedido por ambiente no borra lo que guardó el Paso 2 (ambiente, plazo, zócalo…)."""
import pytest
from sqlalchemy import select

from app.models.quote import Quote
from app.modules.agent.agent import AgentService
from app.modules.quote_engine.calc_preserva import claves_que_sobreviven, preservar_claves_pedido
from tests.pedido_fixtures import guardar, pedido_de_seis, quote, sector, tramo

DEL_PASO_2 = {"plazo": "3 semanas", "zocalo": "Sí, 5 cm", "tipo_obra": "particular", "forma_pago": "Contado",
              "context_defaults": ["forma_pago"], "pileta_qty_cero": True}


def _inputs(plazo="3 semanas", material="Silestone Blanco Norte"):
    return {"client_name": "Javi test", "project": "Javi test - Rosario", "material": material, "localidad": "Rosario",
            "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}], "plazo": plazo, "colocacion": True}


async def _calcular(db_session, qid, **kw):
    res = await AgentService()._execute_tool("calculate_quote", _inputs(**kw), quote_id=qid, db=db_session)
    assert res["ok"] is True, res.get("error")
    db_session.expire_all()
    return (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()


async def _pedido_con_datos(db_session):
    qs = pedido_de_seis()
    qs[0].quote_breakdown = {**qs[0].quote_breakdown, **DEL_PASO_2}
    await guardar(db_session, qs)
    return qs


@pytest.mark.asyncio
async def test_calcular_conserva_las_claves_del_pedido_y_la_vista_nueva(client, db_session):
    await _pedido_con_datos(db_session)
    q = await _calcular(db_session, "raiz")
    bd = q.quote_breakdown
    assert bd["ambiente"]["clave"] == "cocina"
    for k, v in DEL_PASO_2.items():
        assert bd[k] == v, k
    assert bd["total_ars"] and bd["mo_items"]  # y el cálculo quedó
    j = (await client.get("/api/quotes/raiz/pedido")).json()
    assert j["vista"] == "nueva"
    assert "cocina" in [a["clave"] for a in j["ambientes"]]


@pytest.mark.asyncio
async def test_recalcular_tambien_conserva_el_ambiente(client, db_session):
    await _pedido_con_datos(db_session)
    await _calcular(db_session, "raiz")
    q = await _calcular(db_session, "raiz")  # segundo cálculo, ya sobre un breakdown calculado
    assert q.quote_breakdown["ambiente"]["clave"] == "cocina" and q.quote_breakdown["zocalo"] == "Sí, 5 cm"
    assert (await client.get("/api/quotes/raiz/pedido")).json()["vista"] == "nueva"


@pytest.mark.asyncio
async def test_las_claves_del_calculo_se_actualizan_y_no_quedan_viejas(db_session):
    qs = pedido_de_seis()
    qs[0].quote_breakdown = {**qs[0].quote_breakdown, **DEL_PASO_2, "material_name": "VIEJO", "total_ars": 1, "mo_items": [{"x": 1}],
                             "delivery_days": "90 días", "localidad": "Funes"}
    await guardar(db_session, qs)
    q = await _calcular(db_session, "raiz")
    bd = q.quote_breakdown
    assert bd["material_name"] != "VIEJO" and bd["total_ars"] != 1 and bd["mo_items"] != [{"x": 1}]
    assert bd["localidad"] == "Rosario"
    assert bd["delivery_days"] == "3 semanas" == bd["plazo"]  # un solo plazo: el del operador, no el «90 días» viejo


def test_el_plazo_del_paso_2_alinea_delivery_days():
    nuevo = preservar_claves_pedido({"delivery_days": "A confirmar", "total_ars": 5}, {"plazo": "3 semanas"})
    assert nuevo["delivery_days"] == "3 semanas" and nuevo["plazo"] == "3 semanas"
    sin = preservar_claves_pedido({"delivery_days": "30 días"}, {"ambiente": {"clave": "x"}})
    assert sin["delivery_days"] == "30 días" and "plazo" not in sin


@pytest.mark.asyncio
async def test_el_hermano_no_se_toca(db_session):
    await _pedido_con_datos(db_session)
    await _calcular(db_session, "raiz")
    b = (await db_session.execute(select(Quote).where(Quote.id == "bb"))).scalar_one()
    assert b.quote_breakdown["ambiente"]["clave"] == "bano-2" and "total_ars" not in b.quote_breakdown


@pytest.mark.asyncio
async def test_recalculo_por_opciones_conserva_el_ambiente(client, db_session):
    from app.modules.quote_engine.calculator import calculate_quote
    qs = pedido_de_seis()
    r = calculate_quote({**_inputs(), "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}]})
    dr = qs[0].quote_breakdown["dual_read_result"]
    qs[0].quote_breakdown = {**r, **DEL_PASO_2, "ambiente": qs[0].quote_breakdown["ambiente"], "dual_read_result": dr,
                             "project_source": "inferred"}
    await guardar(db_session, qs)
    resp = await client.patch("/api/quotes/raiz/options", json={"anafe": True})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    bd = (await db_session.execute(select(Quote).where(Quote.id == "raiz"))).scalar_one().quote_breakdown
    assert bd["ambiente"]["clave"] == "cocina" and bd["zocalo"] == "Sí, 5 cm" and bd["forma_pago"] == "Contado"
    assert (await client.get("/api/quotes/raiz/pedido")).json()["vista"] == "nueva"


def test_la_lista_sale_de_la_config(monkeypatch):
    from app.modules.quote_engine import calc_preserva
    assert {"ambiente", "plazo", "zocalo", "tipo_obra", "forma_pago", "context_defaults", "pileta_qty_cero"} <= set(claves_que_sobreviven())
    monkeypatch.setattr(calc_preserva, "contexto_por_ambiente_config", lambda: {"claves_que_sobreviven_al_calculo": ["otra"]})
    nuevo = preservar_claves_pedido({"total_ars": 5}, {"ambiente": {"clave": "x"}, "otra": 1})
    assert nuevo == {"total_ars": 5, "otra": 1}  # solo lo que dice la config
