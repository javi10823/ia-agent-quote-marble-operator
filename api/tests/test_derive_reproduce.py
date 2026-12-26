"""Recotizar con el MISMO material tiene que dar el mismo total, m² y mano de obra (con y sin `quote.pieces`).

Cubre presupuestos nuevos (el desglose guarda lo pedido) y viejos (sin esas claves: se leen de la MO).
"""
import copy

import pytest
from sqlalchemy import select, update

from app.core.database import get_db
from app.main import app
from app.models.quote import Quote
from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.recalc_options import CLAVES_DEL_PEDIDO, rebuild_input

GRANDE = [{"description": "Mesada", "largo": 2.9, "prof": 0.6, "quantity": 6}]
CHICA = [{"description": "Mesada", "largo": 2.0, "prof": 0.6}]
FALDON = [*CHICA, {"description": "Faldón frente", "largo": 2.0, "alto": 0.05}]


def _input(pieces, material="Silestone Blanco Norte", **extra):
    return {
        "client_name": "Juan Perez", "project": "Cocina", "material": material, "pieces": copy.deepcopy(pieces),
        "localidad": "rosario", "colocacion": False, "plazo": "30 dias", **extra,
    }


CASOS = {
    "edificio_otros_m2": _input(CHICA, is_edificio=True, edificio_otros_m2=40),
    "edificio_descuento_pedido": _input(CHICA, is_edificio=True, discount_pct=18),
    "flete_qty_edificio": _input(GRANDE, is_edificio=True, flete_qty=7),
    "flete_qty_particular": _input(CHICA, flete_qty=3),
    "pulido": _input(CHICA, pulido=True, pulido_ml=3.5),
    "buna": _input(FALDON, frentin=True, buna=True, faldon_recto=True),
    "faldon_recto": _input(FALDON, frentin=True, faldon_recto=True),
    "sin_frentin": _input(FALDON, frentin=False),
    "dos_modelos": _input(CHICA, pileta="empotrada_johnson", pileta_modelos=[
        {"sku": "QUADRAQ71A", "quantity": 2}, {"sku": "O340", "quantity": 1}]),
}


async def _guardar(client, bd, pieces, **cols):
    qid = (await client.post("/api/quotes")).json()["id"]
    async for db in app.dependency_overrides[get_db]():
        await db.execute(update(Quote).where(Quote.id == qid).values(
            client_name=bd["client_name"], project=bd["project"], material=bd["material_name"],
            quote_breakdown=bd, pieces=pieces, total_ars=bd["total_ars"], total_usd=bd["total_usd"], **cols))
        await db.commit()
    return qid


async def _derivar(client, qid, material):
    resp = await client.post(f"/api/quotes/{qid}/derive-material", json={"material": material})
    assert resp.status_code == 200, resp.text
    async for db in app.dependency_overrides[get_db]():
        q = (await db.execute(select(Quote).where(Quote.id == resp.json()["quote_id"]))).scalar_one()
        return q.quote_breakdown


def _precio(bd):
    return {
        "total_ars": bd["total_ars"], "total_usd": bd["total_usd"], "m2": bd["material_m2"],
        "mo": [(m["description"], m["quantity"], m["total"]) for m in bd["mo_items"]],
        "sinks": [(s["name"], s["quantity"], s["unit_price"]) for s in bd["sinks"]],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("viejo", [False, True], ids=["nuevo", "viejo"])
@pytest.mark.parametrize("con_pieces", [True, False], ids=["con_pieces", "sin_pieces"])
@pytest.mark.parametrize("caso", list(CASOS))
async def test_mismo_material_mismo_precio(client, caso, con_pieces, viejo):
    entrada = CASOS[caso]
    bd = calculate_quote(copy.deepcopy(entrada))
    assert bd["ok"], bd
    if viejo:
        bd = {k: v for k, v in bd.items() if k not in CLAVES_DEL_PEDIDO}
    qid = await _guardar(client, bd, entrada["pieces"] if con_pieces else None)
    nuevo = await _derivar(client, qid, bd["material_name"])
    assert _precio(nuevo) == _precio(bd)


@pytest.mark.parametrize("caso", list(CASOS))
def test_recalcular_desde_opciones_mismo_precio(caso):
    bd = calculate_quote(copy.deepcopy(CASOS[caso]))
    nuevo = calculate_quote(rebuild_input(bd, CASOS[caso]["pieces"]))
    assert _precio(nuevo) == _precio(bd)


@pytest.mark.asyncio
async def test_descuento_automatico_se_recalcula(client):
    bd = calculate_quote(_input(GRANDE, material="Granito Gris Mara"))
    assert (bd["material_currency"], bd["discount_pct"]) == ("ARS", 8)
    nuevo = await _derivar(client, await _guardar(client, bd, GRANDE), "Silestone Blanco Norte")
    assert nuevo["discount_pct"] == 5


@pytest.mark.asyncio
async def test_descuento_pedido_se_conserva(client):
    bd = calculate_quote(_input(GRANDE, material="Granito Gris Mara", discount_pct=8))
    nuevo = await _derivar(client, await _guardar(client, bd, GRANDE), "Silestone Blanco Norte")
    assert nuevo["discount_pct"] == 8


@pytest.mark.asyncio
async def test_descuento_viejo_dudoso_se_copia_y_avisa(client):
    bd = calculate_quote(_input(GRANDE, material="Granito Gris Mara"))
    del bd["discount_pct_pedido"]
    nuevo = await _derivar(client, await _guardar(client, bd, GRANDE), "Silestone Blanco Norte")
    assert nuevo["discount_pct"] == 8
    assert any("no se sabe" in w for w in nuevo["warnings"])


@pytest.mark.asyncio
async def test_lo_calculado_manda_sobre_columnas_viejas(client):
    """El panel de opciones saca el anafe sin tocar la columna."""
    bd = calculate_quote(_input(CHICA, anafe=False))
    qid = await _guardar(client, bd, CHICA, anafe=True, pileta="apoyo", localidad="funes")
    assert _precio(await _derivar(client, qid, bd["material_name"])) == _precio(bd)


def test_rotulo_con_cantidad_una_sola_vez():
    fila = {"description": "Mesada", "largo": 2.0, "prof": 0.6, "quantity": 2}
    bd = calculate_quote(_input([{**fila, "m2_override": 1.3}, {**fila, "m2_override": 1.4}]))
    assert bd["sectors"][0]["pieces"] == ["2.00 × 0.60 Mesada * (×4)"]


@pytest.mark.asyncio
async def test_lo_sacado_por_chat_no_vuelve(client):
    from app.modules.agent.agent import AgentService

    bd = calculate_quote(_input(CHICA, colocacion=True, anafe=True))
    qid = await _guardar(client, bd, CHICA, colocacion=True, anafe=True)
    async for db in app.dependency_overrides[get_db]():
        res = await AgentService()._execute_tool(
            "patch_quote_mo", {"remove_items": ["colocación", "anafe", "flete"]}, quote_id=qid, db=db)
        assert res["ok"], res
        patched = (await db.execute(select(Quote).where(Quote.id == qid))).scalar_one().quote_breakdown
    assert _precio(await _derivar(client, qid, bd["material_name"])) == _precio(patched)
