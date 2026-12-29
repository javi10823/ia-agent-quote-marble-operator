"""Una línea que el operador eliminó en Cálculo no vuelve sola al recalcular (visto en producción, 29/12)."""
import copy

import pytest

from app.modules.quote_engine import calc_edit
from app.modules.quote_engine.calculator import calculate_quote
from tests.test_calc_edit import _reload, _seed
from tests.test_quote_options_endpoint import _card
from tests.test_recalc_options import SILESTONE


def _linea(g, texto):
    return next(x for x in g["lines"] if texto in x["label"].lower())


async def _armar(db_session):
    r = calculate_quote(copy.deepcopy(SILESTONE))
    qid = await _seed(db_session, bd={**r, "dual_read_result": _card()})
    return qid, r


async def _lineas(client, qid):
    return (await client.get(f"/api/quotes/{qid}/calculation")).json()


async def _eliminar(client, qid, texto):
    key = _linea(await _lineas(client, qid), texto)["key"]
    r = await client.patch(f"/api/quotes/{qid}/calculation/lines/{key}", json={"action": "delete"})
    assert r.status_code == 200, r.text
    return key


@pytest.mark.asyncio
async def test_lo_eliminado_sigue_eliminado_al_cambiar_otra_opcion_y_se_puede_deshacer(client, db_session):
    qid, _ = await _armar(db_session)
    await _eliminar(client, qid, "flete")
    for tomas in (4, 1):  # y sigue afuera en más de un recálculo
        out = await client.patch(f"/api/quotes/{qid}/options", json={"tomas_qty": tomas})
        assert out.status_code == 200, out.text
        g = await _lineas(client, qid)
        assert _linea(g, "flete")["deleted"] and not g["editsLost"]
        q = await _reload(db_session, qid)
        assert not any(m["description"].lower().startswith("flete") for m in q.quote_breakdown["mo_items"])
        assert q.total_ars == q.quote_breakdown["total_ars"] == out.json()["total_ars"]

    key = _linea(g, "flete")["key"]
    assert (await client.delete(f"/api/quotes/{qid}/calculation/lines/{key}")).status_code == 200
    await client.patch(f"/api/quotes/{qid}/options", json={"tomas_qty": 2})
    assert not _linea(await _lineas(client, qid), "flete")["deleted"]  # deshecho queda deshecho


@pytest.mark.asyncio
async def test_si_el_operador_vuelve_a_elegir_la_opcion_la_linea_vuelve(client, db_session):
    qid, _ = await _armar(db_session)
    await _eliminar(client, qid, "anafe")
    await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    await client.patch(f"/api/quotes/{qid}/options", json={"anafe": True})
    assert not _linea(await _lineas(client, qid), "anafe")["deleted"]


@pytest.mark.asyncio
async def test_un_precio_corregido_se_pierde_y_se_avisa_pero_lo_eliminado_no(client, db_session):
    qid, _ = await _armar(db_session)
    await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "set_price", "value": 99999})
    await _eliminar(client, qid, "flete")
    out = await client.patch(f"/api/quotes/{qid}/options", json={"tomas_qty": 4})
    assert out.json()["edits_discarded"] is True
    g = await _lineas(client, qid)
    assert g["editsLost"] and _linea(g, "flete")["deleted"]


def test_el_material_eliminado_y_la_pileta_siguen_afuera_en_un_calculo_nuevo():
    r = calculate_quote(copy.deepcopy(SILESTONE))
    viejo = calc_edit.apply_edit(calc_edit.apply_edit(r, "material", "delete"), "sink-0", "delete")
    nuevo = calculate_quote(copy.deepcopy(SILESTONE))
    calc_edit.volver_a_eliminar(nuevo, viejo)
    assert nuevo["total_usd"] == 0 and nuevo["sinks"] == []
    assert calc_edit.restore_line(nuevo)["total_ars"] == r["total_ars"]


def test_una_linea_que_hoy_no_esta_se_recuerda_para_cuando_vuelva():
    r = calculate_quote(copy.deepcopy(SILESTONE))
    idx = next(i for i, m in enumerate(r["mo_items"]) if "anafe" in m["description"].lower())
    viejo = calc_edit.apply_edit(r, f"mo-{idx}", "delete")
    sin = calculate_quote({**copy.deepcopy(SILESTONE), "anafe": False})
    calc_edit.volver_a_eliminar(sin, viejo)
    sin = calc_edit.apply_edit(sin, "mo-0", "set_qty", 2)  # otra corrección no lo olvida
    con = calculate_quote(copy.deepcopy(SILESTONE))
    calc_edit.volver_a_eliminar(con, sin)
    assert not any("anafe" in m["description"].lower() for m in con["mo_items"])


@pytest.mark.asyncio
async def test_el_recalculo_del_agente_tambien_lo_respeta(client):
    from tests.test_opciones_quitadas import _chat, _descs, _original
    from tests.test_recalculo_respeta_lo_sacado import ENTRADA

    _, qid = await _original(client, ENTRADA)
    key = _linea(await _lineas(client, qid), "anafe")["key"]
    await client.patch(f"/api/quotes/{qid}/calculation/lines/{key}", json={"action": "delete"})
    nuevo = await _chat(qid, "calculate_quote", copy.deepcopy(ENTRADA), "cambiá el plazo")
    assert "Agujero anafe" not in _descs(nuevo)
    assert _linea(await _lineas(client, qid), "anafe")["deleted"]
    vuelto = await _chat(qid, "calculate_quote", copy.deepcopy(ENTRADA), "agregá el anafe")
    assert "Agujero anafe" in _descs(vuelto)
