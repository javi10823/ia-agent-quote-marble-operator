"""Lo que se saca con `patch_quote_mo` no vuelve (chat, panel de opciones, derivar) y el chat respeta lo último dicho."""
import copy

import pytest
from sqlalchemy import select

from app.core.database import get_db
from app.main import app
from app.models.quote import Quote
from app.modules.agent.agent import AgentService
from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.recalc_options import apply_options, rebuild_input
from tests.test_derive_reproduce import CHICA, FALDON, GRANDE, _derivar, _guardar, _input, _precio

PIEZAS = [*FALDON, {"description": "Alzada", "largo": 2.0, "alto": 0.6}]
TODO = _input(
    PIEZAS, pileta="empotrada_cliente", anafe=True, colocacion=True, frentin=True, buna=True,
    pulido=True, pulido_ml=3, regrueso=True, regrueso_ml=2, tomas_qty=2,
)
ITEMS = ["pileta", "frentin", "pulido", "regrueso", "buña", "corte 45", "inglete", "tomas", "faldón",
         "colocacion", "anafe", "flete"]


async def _chat(qid, tool, inputs, mensaje=""):
    async for db in app.dependency_overrides[get_db]():
        res = await AgentService()._execute_tool(tool, inputs, quote_id=qid, db=db, current_user_message=mensaje)
        assert res["ok"], res
        return (await db.execute(select(Quote).where(Quote.id == qid))).scalar_one().quote_breakdown


async def _original(client, entrada=TODO):
    bd = calculate_quote(copy.deepcopy(entrada))
    assert bd["ok"], bd
    return bd, await _guardar(client, bd, entrada["pieces"])


def _descs(bd):
    return [m["description"] for m in bd["mo_items"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("camino", ["chat", "opciones", "derivar"])
@pytest.mark.parametrize("item", ITEMS)
async def test_lo_sacado_no_vuelve(client, item, camino):
    bd, qid = await _original(client)
    patched = await _chat(qid, "patch_quote_mo", {"remove_items": [item]})
    sacados = set(_descs(bd)) - set(_descs(patched))
    assert sacados, f"no sacó nada: {item}"
    if camino == "chat":
        # El modelo repite todas las opciones del historial.
        nuevo = await _chat(qid, "calculate_quote", copy.deepcopy(TODO), "cambiá el plazo")
    elif camino == "opciones":
        nuevo = calculate_quote(rebuild_input(patched, TODO["pieces"]))
    else:
        nuevo = await _derivar(client, qid, patched["material_name"])
    assert not sacados & set(_descs(nuevo))
    assert _precio(nuevo) == _precio(patched)


@pytest.mark.asyncio
async def test_pedirlo_de_nuevo_lo_devuelve_una_sola_vez(client):
    bd, qid = await _original(client)
    await _chat(qid, "patch_quote_mo", {"remove_items": ["anafe"]})
    nuevo = await _chat(qid, "calculate_quote", copy.deepcopy(TODO), "agregá de nuevo el anafe")
    assert _descs(nuevo).count("Agujero anafe") == 1


def test_prenderlo_en_opciones_lo_devuelve():
    data = rebuild_input({**calculate_quote(copy.deepcopy(TODO)), "mo_excluidos": ["agujero anafe"], "anafe": False},
                         TODO["pieces"])
    assert apply_options(data, {"anafe": True}) is None
    assert "Agujero anafe" in _descs(calculate_quote(data))


def _fletes(bd):
    return next(m["quantity"] for m in bd["mo_items"] if m["description"].startswith("Flete"))


@pytest.mark.asyncio
@pytest.mark.parametrize("mensaje,esperado", [
    ("que sean 3 viajes", 3), ("ahora tres fletes", 3), ("cambiá el plazo", 5), ("dejá el flete como está", 5),
])
async def test_fletes_el_mensaje_manda_sobre_lo_guardado(client, mensaje, esperado):
    entrada = _input(CHICA, flete_qty=5)
    _, qid = await _original(client, entrada)
    pedido = {k: v for k, v in entrada.items() if k != "flete_qty"}
    assert _fletes(await _chat(qid, "calculate_quote", copy.deepcopy(pedido), mensaje)) == esperado


@pytest.mark.asyncio
async def test_pulido_guardado_sigue_en_el_recalculo_por_chat(client):
    entrada = _input(CHICA, pulido=True, pulido_ml=3.5)
    bd, qid = await _original(client, entrada)
    pedido = {k: v for k, v in entrada.items() if k not in ("pulido", "pulido_ml")}
    assert _precio(await _chat(qid, "calculate_quote", pedido, "cambiá el plazo")) == _precio(bd)


@pytest.mark.asyncio
async def test_descuento_automatico_repetido_por_el_modelo_no_pasa_a_manual(client):
    entrada = _input(GRANDE, material="Granito Gris Mara")
    _, qid = await _original(client, entrada)
    nuevo = await _chat(qid, "calculate_quote", {**copy.deepcopy(entrada), "discount_pct": 8}, "cambiá el plazo")
    assert (nuevo["discount_pct"], nuevo["discount_pct_pedido"]) == (8, 0)
