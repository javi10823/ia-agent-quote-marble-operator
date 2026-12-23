"""PR 2 · Estado guardado: confirmar → calcular → recalcular → releer desde una sesión nueva.

Los esperados se escriben a mano desde el pedido (2,60 × 0,60; ×12; etc.) y las reglas del negocio: ninguno sale
de la lógica probada."""
import copy

import pytest

from app.modules.agent.agent import AgentService
from app.modules.agent.router import _extract_calc_pieces_from_dual_read
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.recalc_options import rebuild_input
from tests.pedido_fixtures import guardar, pedido_de_seis, quote, releer, sector, tramo


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


COCINA = {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}


def _descripciones(bd):
    return [(m["description"], m["quantity"]) for m in bd["mo_items"]]


def _cantidad(bd, texto):
    return sum(m["quantity"] for m in bd["mo_items"] if texto in m["description"].lower())


async def _cocina_sola(db_session, tramos=None, spa_extra=None):
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM",
              [sector("s1", "cocina", "Cocina", tramos or [tramo("Mesada cocina", 2.6, 0.6)])])
    await guardar(db_session, [q])


async def _confirmar(client, **respuestas):
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": [{"clave": "cocina", "respuestas": {**COCINA, **respuestas}}]})
    assert r.status_code == 200, r.text


async def _calcular(db_session, qid="raiz", **extra):
    entrada = {"client_name": "Javi test", "project": "Javi test - Rosario", "material": "Silestone Blanco Norte",
               "localidad": "Rosario", "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}],
               "colocacion": True, **extra}
    res = await AgentService()._execute_tool("calculate_quote", entrada, quote_id=qid, db=db_session)
    assert res["ok"] is True, res.get("error")
    return res


@pytest.mark.asyncio
async def test_no_lleva_despues_de_calcular_apaga_el_regrueso(client, db_session, db_engine):
    await _cocina_sola(db_session)
    await _confirmar(client)  # borde Regrueso sobre 2,60 ml de mesada
    await _calcular(db_session, regrueso=True, regrueso_ml=2.6)
    assert (await releer(db_engine, "raiz")).quote_breakdown["regrueso_ml"] == 2.6
    await _confirmar(client, borde="No lleva")  # el operador cambia de idea después de calcular
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd["regrueso"] is False
    assert "regrueso_ml" not in bd
    assert "regrueso" not in rebuild_input(bd, _extract_calc_pieces_from_dual_read(bd["dual_read_result"]))


@pytest.mark.asyncio
async def test_localidad_del_paso_2_sobrevive_al_calculo(client, db_session, db_engine):
    await _cocina_sola(db_session)
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"localidad": "Funes"}})
    assert r.status_code == 200, r.text
    await _confirmar(client)
    await _calcular(db_session, localidad="Rosario")  # el modelo manda otra localidad
    q = await releer(db_engine, "raiz")
    assert q.quote_breakdown["localidad"] == "Funes" and q.localidad == "Funes"
    assert any("funes" in m["description"].lower() for m in q.quote_breakdown["mo_items"] if "flete" in m["description"].lower())


@pytest.mark.asyncio
async def test_cocina_x12_cobra_12_piletas_y_12_anafes_releido(client, db_session, db_engine):
    t = tramo("Mesada cocina", 2.6, 0.6)
    t["quantity"] = 12
    await _cocina_sola(db_session, [t])
    await _confirmar(client, borde="No lleva")
    # el modelo no sabe del ×12: manda 1 pileta y 1 anafe
    await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=1, anafe=True, pieces=[
        {"description": "Mesada cocina", "largo": 2.6, "prof": 0.6, "quantity": 12}])
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert _cantidad(bd, "pegado pileta") == 12
    assert _cantidad(bd, "agujero anafe") == 12


@pytest.mark.asyncio
async def test_calcular_dos_veces_es_idempotente(client, db_session, db_engine):
    await _cocina_sola(db_session)
    await _confirmar(client, borde="No lleva")
    await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=1)
    primero = (await releer(db_engine, "raiz")).quote_breakdown
    await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=1)
    segundo = (await releer(db_engine, "raiz")).quote_breakdown
    assert (segundo["total_ars"], segundo["total_usd"]) == (primero["total_ars"], primero["total_usd"])
    assert _descripciones(segundo) == _descripciones(primero)
    descs = [d for d, _ in _descripciones(segundo)]
    assert len(descs) == len(set(descs)), f"servicios duplicados: {descs}"
    assert _cantidad(segundo, "pegado pileta") == 1  # una pileta en la cocina de 2,60 × 0,60


@pytest.mark.asyncio
async def test_confirmar_dos_veces_no_cambia_el_desglose(client, db_session, db_engine):
    await _cocina_sola(db_session)
    await _confirmar(client)
    uno = copy.deepcopy((await releer(db_engine, "raiz")).quote_breakdown)
    await _confirmar(client)
    dos = (await releer(db_engine, "raiz")).quote_breakdown
    # `context_defaults` (la lista «Asumí» de la pantalla) se vacía en la 2.ª confirmación porque los valores ya están
    # guardados: hallazgo informado en el PR 2, sin efecto sobre importes ni servicios, por eso no entra en la comparación.
    sin_etiqueta = lambda d: {k: v for k, v in d.items() if k != "context_defaults"}  # noqa: E731
    assert sin_etiqueta(dos) == sin_etiqueta(uno)


@pytest.mark.asyncio
async def test_calcular_raiz_no_toca_hermanos(client, db_session, db_engine):
    await guardar(db_session, pedido_de_seis())
    antes = {qid: copy.deepcopy((await releer(db_engine, qid)).quote_breakdown) for qid in ("c2", "b1", "bb", "lv", "qn")}
    await _calcular(db_session, "raiz")
    for qid, bd in antes.items():
        assert (await releer(db_engine, qid)).quote_breakdown == bd, qid
    assert "total_ars" not in (await releer(db_engine, "bb")).quote_breakdown  # el que no tenía cálculo sigue sin él
    assert (await releer(db_engine, "raiz")).quote_breakdown["total_ars"]


@pytest.mark.asyncio
async def test_valores_pertenecen_al_ambiente_y_material(client, db_session, db_engine):
    await guardar(db_session, pedido_de_seis())
    await _calcular(db_session, "raiz")
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd["ambiente"]["clave"] == "cocina"
    assert bd["material_name"] == "SILESTONE BLANCO NORTE"
    assert set(bd.get("servicios_por_ambiente") or {}) <= {"cocina", "isla"}
    assert {p["description"] for p in bd["piece_details"]} <= {"Mesada cocina", "Isla"}
    # el hermano del otro material no heredó nada de este cálculo
    hermano = (await releer(db_engine, "c2")).quote_breakdown
    assert "material_name" not in hermano and "piece_details" not in hermano


@pytest.mark.asyncio
async def test_regrueso_1ml_real_no_es_por_defecto(client, db_session, db_engine):
    await _cocina_sola(db_session, [tramo("Mesada cocina", 1.0, 0.6)])
    await _confirmar(client)  # regrueso sobre una mesada de 1,00 m: 1 ml REAL, respaldado por la pieza
    await _calcular(db_session, regrueso=True, regrueso_ml=1.0, pieces=[{"description": "Mesada cocina", "largo": 1.0, "prof": 0.6}])
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd["regrueso_ml"] == 1.0
    assert "regrueso_ml_sin_respaldo" not in bd


@pytest.mark.asyncio
async def test_regrueso_sin_metros_se_marca_sin_respaldo_y_el_recalculo_no_lo_blanquea(client, db_session, db_engine):
    await _cocina_sola(db_session)
    await _calcular(db_session, regrueso=True)  # sin pieza de regrueso ni metros: el cálculo cobra 1 ml por defecto
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert bd["regrueso_ml"] == 1 and bd["regrueso_ml_sin_respaldo"] is True
    entrada = rebuild_input(bd, _extract_calc_pieces_from_dual_read(bd["dual_read_result"]))
    assert entrada["regrueso_ml_sin_respaldo"] is True  # un recálculo no convierte el 1 por defecto en dato declarado


@pytest.mark.asyncio
@pytest.mark.parametrize("por_defecto", [True, False])
async def test_el_flete_sale_de_la_localidad_real_y_no_de_la_de_defecto(client, db_session, db_engine, por_defecto):
    """La puso el sistema → manda la que lee el cálculo (Funes). La cargó el operador → manda la suya (Rosario)."""
    await _cocina_sola(db_session)
    await _confirmar(client)
    q = await releer(db_engine, "raiz")
    bd = {**q.quote_breakdown, "localidad": "Rosario", **({"localidad_source": "defecto"} if por_defecto else {})}
    from sqlalchemy import update

    from app.models.quote import Quote

    await db_session.execute(update(Quote).where(Quote.id == "raiz").values(localidad="Rosario", quote_breakdown=bd))
    await db_session.commit()

    res = await _calcular(db_session, localidad="Funes")

    esperada = "Funes" if por_defecto else "Rosario"
    (flete,) = [m for m in res["mo_items"] if "flete" in m["description"].lower()]
    assert esperada.lower() in flete["description"].lower(), flete
    q = await releer(db_engine, "raiz")
    assert q.localidad == esperada
    assert q.quote_breakdown.get("localidad_source") != "defecto"
