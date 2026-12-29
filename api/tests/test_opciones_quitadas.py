"""`patch_quote_mo` apaga la opción de lo que saca; prenderla de nuevo se cobra. Fletes: manda el mensaje actual."""
import copy

import pytest
from sqlalchemy import select

from app.core.database import get_db
from app.main import app
from app.models.quote import Quote
from app.modules.agent.agent import AgentService
from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.recalc_options import apply_options, rebuild_input
from tests.test_derive_reproduce import CHICA, FALDON, _derivar, _guardar, _input

TODO = _input(FALDON, anafe=True, colocacion=True, frentin=True, buna=True, pulido=True, pulido_ml=3)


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
@pytest.mark.parametrize("palabras,renglones,apagado", [
    (["pulido"], ["Pulido de cantos x ml"], {"pulido": False, "pulido_ml": 0}),
    (["buña"], ["Buña"], {"buna": False}),
    (["corte 45"], ["Corte 45"], {"inglete": False, "faldon_recto": True}),
    (["frentín", "corte", "buña"], ["Armado frentín", "Corte 45", "Buña"], {"frentin": False}),
    (["colocación"], ["Colocación"], {"colocacion": False}),
    (["anafe"], ["Agujero anafe"], {"anafe": False}),
    (["flete"], [], {"skip_flete": True, "flete_qty": None}),
])
async def test_sacar_apaga_la_opcion_y_derivar_no_lo_cobra(client, palabras, renglones, apagado):
    _, qid = await _original(client)
    patched = await _chat(qid, "patch_quote_mo", {"remove_items": palabras})
    assert {k: patched[k] for k in apagado} == apagado
    nuevo = await _derivar(client, qid, patched["material_name"])
    assert not set(renglones) & set(_descs(nuevo))
    assert nuevo["total_ars"] == patched["total_ars"]


@pytest.mark.asyncio
async def test_pulido_sacado_no_vuelve_solo_y_se_cobra_si_lo_piden(client):
    _, qid = await _original(client)
    await _chat(qid, "patch_quote_mo", {"remove_items": ["pulido"]})
    pedido = {k: v for k, v in TODO.items() if k not in ("pulido", "pulido_ml")}
    assert "Pulido de cantos x ml" not in _descs(await _chat(qid, "calculate_quote", copy.deepcopy(pedido), "recalculá"))
    assert "Pulido de cantos x ml" in _descs(await _chat(qid, "calculate_quote", copy.deepcopy(TODO), "con pulido 3 ml"))


@pytest.mark.asyncio
async def test_prenderlo_de_nuevo_se_cobra(client):
    _, qid = await _original(client)
    await _chat(qid, "patch_quote_mo", {"remove_items": ["frentín", "corte", "buña", "colocación", "anafe"]})
    nuevo = await _chat(qid, "calculate_quote", copy.deepcopy(TODO), "volvé a poner todo")
    assert {"Armado frentín", "Colocación", "Agujero anafe"} <= set(_descs(nuevo))


@pytest.mark.asyncio
async def test_prenderlo_desde_el_formulario_o_las_opciones_se_cobra(client):
    _, qid = await _original(client)
    patched = await _chat(qid, "patch_quote_mo", {"remove_items": ["colocación", "anafe"]})
    data = rebuild_input(patched, FALDON)
    assert apply_options(data, {"anafe": True, "colocacion": True}) is None
    assert {"Colocación", "Agujero anafe"} <= set(_descs(calculate_quote(data)))
    assert (await client.patch(f"/api/quotes/{qid}", json={"colocacion": True, "anafe": True})).status_code == 200
    nuevo = await _derivar(client, qid, patched["material_name"])
    assert {"Colocación", "Agujero anafe"} <= set(_descs(nuevo))


def _fletes(bd):
    return [m["quantity"] for m in bd["mo_items"] if m["description"].startswith("Flete")]


@pytest.mark.asyncio
@pytest.mark.parametrize("mensaje,esperado", [
    ("que sean 3 viajes", 3), ("ahora tres fletes", 3), ("cambiá el plazo", 5),
    ("Flete + toma de medidas × 1 UNO SOLO", 1), ("mandalo, el viaje a 9 de Julio", 5),
    ("obra en 9 de julio, flete a 9 de Julio", 5), ("agregá un flete más", 5),
    ("el flete igual; agregá agujero de toma x 2", 5), ("el flete igual, agregá agujero de toma x 2", 5),
    ("Flete + toma de medidas × 1", 1),
    ("3 en vez de 5 fletes", 3), ("poné 2 en lugar de 5 viajes", 2),
])
async def test_cantidad_de_fletes(client, mensaje, esperado):
    entrada = _input(CHICA, flete_qty=5)
    _, qid = await _original(client, entrada)
    pedido = {k: v for k, v in entrada.items() if k != "flete_qty"}
    assert _fletes(await _chat(qid, "calculate_quote", copy.deepcopy(pedido), mensaje)) == [esperado]


@pytest.mark.asyncio
async def test_flete_sacado_vuelve_al_pedir_cantidad(client):
    _, qid = await _original(client, _input(CHICA, flete_qty=5))
    await _chat(qid, "patch_quote_mo", {"remove_items": ["flete"]})
    nuevo = await _chat(qid, "calculate_quote", _input(CHICA), "poné 2 fletes")
    assert _fletes(nuevo) == [2]


@pytest.mark.asyncio
async def test_retira_en_un_viaje_sigue_sin_flete(client):
    _, qid = await _original(client, _input(CHICA, skip_flete=True))
    nuevo = await _chat(qid, "calculate_quote", _input(CHICA), "lo retira el cliente en un viaje")
    assert _fletes(nuevo) == []
