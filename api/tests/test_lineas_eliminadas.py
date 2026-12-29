"""Una línea que el operador eliminó en Cálculo no vuelve sola al recalcular (visto en producción, 29/12)."""
import copy

import pytest

from app.modules.quote_engine import calc_edit
from app.modules.quote_engine.calculator import calculate_quote
from tests.test_calc_edit import _reload, _seed
from tests.test_quote_options_endpoint import _card
from tests.test_recalc_options import SILESTONE


SILESTONE_AGENTE = {**SILESTONE, "localidad": "rosario"}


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


def _sin(r, texto):
    return not any(texto in m["description"].lower() for m in r["mo_items"])


def test_si_se_apaga_la_opcion_y_se_vuelve_a_prender_se_cobra():
    r = calculate_quote(copy.deepcopy(SILESTONE))
    idx = next(i for i, m in enumerate(r["mo_items"]) if "anafe" in m["description"].lower())
    viejo = calc_edit.apply_edit(r, f"mo-{idx}", "delete")
    sin = calculate_quote({**copy.deepcopy(SILESTONE), "anafe": False})
    calc_edit.volver_a_eliminar(sin, viejo)
    con = calculate_quote(copy.deepcopy(SILESTONE))
    calc_edit.volver_a_eliminar(con, sin)
    assert not _sin(con, "anafe")


def test_otro_material_se_cobra_entero_y_lo_demas_sigue_eliminado():
    r = calculate_quote(copy.deepcopy(SILESTONE))
    viejo = calc_edit.apply_edit(calc_edit.apply_edit(r, "material", "delete"), "sink-0", "delete")
    otro = calculate_quote({**copy.deepcopy(SILESTONE), "material": "Granito Gris Mara"})
    assert otro["material_name"] != r["material_name"]
    entero = otro["material_total"]
    calc_edit.volver_a_eliminar(otro, viejo)
    assert otro["material_total"] == entero > 0 and otro["sinks"] == []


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


@pytest.mark.asyncio
async def test_un_cambio_por_chat_no_devuelve_lo_eliminado_y_se_puede_deshacer(client):
    from tests.test_opciones_quitadas import _chat, _descs, _original
    from tests.test_recalculo_respeta_lo_sacado import ENTRADA

    _, qid = await _original(client, ENTRADA)
    for texto in ("anafe", "flete"):
        await _eliminar(client, qid, texto)
    nuevo = await _chat(qid, "patch_quote_mo", {"remove_items": ["pulido"]}, "sacá el pulido")
    assert "Agujero anafe" not in _descs(nuevo) and not any(d.startswith("Flete") for d in _descs(nuevo))
    g = await _lineas(client, qid)
    assert _linea(g, "anafe")["deleted"] and _linea(g, "flete")["deleted"]
    assert (await client.delete(f"/api/quotes/{qid}/calculation/lines/all")).status_code == 200
    assert not any(x["deleted"] for x in (await _lineas(client, qid))["lines"])


@pytest.mark.asyncio
async def test_la_pileta_pedida_de_nuevo_vuelve_entera(client):
    from tests.test_opciones_quitadas import _chat, _original

    _, qid = await _original(client, SILESTONE_AGENTE)
    for texto in ("pileta", "luxor"):
        if any(texto in x["label"].lower() for x in (await _lineas(client, qid))["lines"]):
            await _eliminar(client, qid, texto)
    vuelta = await _chat(qid, "calculate_quote", copy.deepcopy(SILESTONE_AGENTE), "agregá la pileta")
    assert vuelta["sinks"]
    assert not any(x["deleted"] for x in (await _lineas(client, qid))["lines"])


@pytest.mark.asyncio
async def test_las_opciones_de_material_no_cobran_lo_eliminado_ni_lo_recuperan(db_session):
    from app.models.quote import Quote
    from app.modules.quote_engine.material_options import resync_option_quotes

    def calc(inp):
        res = calculate_quote({**copy.deepcopy(SILESTONE), "material": inp["material"]})
        calc_edit.volver_a_eliminar(res, base_bd)  # lo que hace el cálculo de cada opción en el agente
        return res

    r = calculate_quote(copy.deepcopy(SILESTONE))
    flete = next(i for i, m in enumerate(r["mo_items"]) if m["description"].lower().startswith("flete"))
    base_bd = calc_edit.apply_edit(r, f"mo-{flete}", "delete")
    otra = calculate_quote({**copy.deepcopy(SILESTONE), "material": "Granito Gris Mara"})
    anafe = next(i for i, m in enumerate(otra["mo_items"]) if "anafe" in m["description"].lower())
    opcion = calc_edit.apply_edit(otra, f"mo-{anafe}", "delete")  # algo eliminado solo en esta opción
    base = Quote(id="q0", client_name="C", project="P", material="A", status="draft", messages=[])
    hija = Quote(id="q1", client_name="C", project="P", material="Granito Gris Mara", status="draft", messages=[],
                 comparison_group_id="q0", quote_breakdown=opcion, total_ars=1)
    db_session.add_all([base, hija])
    await db_session.commit()
    assert await resync_option_quotes(db_session, base, {}, base_bd, calculate=calc) == 1
    await db_session.commit()
    await db_session.refresh(hija)
    bd = hija.quote_breakdown
    assert _sin(bd, "flete") and _sin(bd, "anafe")
    assert hija.total_ars == bd["total_ars"]
    assert sum(1 for x in calc_edit.build_lines(bd) if x["deleted"]) == 2
    # Deshecho en la base: la opción también vuelve a cobrarlo, y conserva lo que eliminó ella.
    base_bd = calc_edit.restore_line(base_bd)
    assert await resync_option_quotes(db_session, base, {}, base_bd, calculate=calc) == 1
    await db_session.commit()
    await db_session.refresh(hija)
    assert not _sin(hija.quote_breakdown, "flete") and _sin(hija.quote_breakdown, "anafe")
    assert hija.total_ars == hija.quote_breakdown["total_ars"]


def test_volver_a_agregar_lo_unico_eliminado_avisa_que_el_precio_corregido_se_perdio():
    r = calculate_quote(copy.deepcopy(SILESTONE))
    viejo = calc_edit.apply_edit(calc_edit.apply_edit(r, "material", "set_price", 100), "mo-0", "delete")
    nuevo = calculate_quote(copy.deepcopy(SILESTONE))
    calc_edit.volver_a_eliminar(nuevo, {**viejo, "lineas_eliminadas": viejo["lineas_eliminadas"]},
                                [viejo["lineas_eliminadas"][0]])
    assert calc_edit.lost_edits(nuevo) and not calc_edit.active_edits(nuevo)
    assert calc_edit.build_lines(nuevo)
