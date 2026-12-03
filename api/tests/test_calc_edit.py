"""Correcciones a mano del cálculo (paso 4): eliminar / precio / cantidad, recalculo por código y deshacer."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import calc_edit
from app.modules.quote_engine.calculator import compute_mo_totals


def _bd(currency="USD"):
    mo = [
        {"description": "Colocación", "quantity": 4.0, "unit_price": 1000, "base_price": 826, "total": 4000},
        {"description": "Agujero de anafe", "quantity": 1, "unit_price": 500, "base_price": 413, "total": 500},
        {"description": "Flete + toma medidas rosario", "quantity": 1, "unit_price": 2000, "base_price": 1653, "total": 2000},
    ]
    sinks = [{"name": "Johnson Q71", "quantity": 1, "unit_price": 3000}]
    m2, unit = 4.0, 250
    bruto = round(m2 * unit)
    disc = round(bruto * 5 / 100)
    net = bruto - disc
    t = compute_mo_totals(mo, sinks, 10, currency, net, 0)
    return {
        "material_name": "Silestone Blanco", "material_currency": currency, "material_m2": m2,
        "material_price_unit": unit, "material_total_bruto": bruto, "material_total": net,
        "discount_pct": 5, "discount_amount": disc, "mo_discount_pct": 10, "sobrante_m2": 0, "sobrante_total": 0,
        "mo_items": mo, "sinks": sinks, **t,
    }


def _expected(bd):
    return compute_mo_totals(bd["mo_items"], bd["sinks"], bd["mo_discount_pct"], bd["material_currency"],
                             bd["material_total"], bd["sobrante_total"])


def test_cambiar_precio_recalcula_la_linea_y_los_totales_por_codigo():
    bd = _bd()
    out = calc_edit.apply_edit(bd, "mo-0", "set_price", 1500)
    assert out["mo_items"][0]["unit_price"] == 1500 and out["mo_items"][0]["total"] == 6000
    assert out["mo_items"][0]["base_price"] is None  # no se inventa la base s/IVA
    for k, v in _expected(out).items():
        assert out[k] == v
    # el descuento de MO (10%) excluye el flete: 6000 + 500 = 6500 → 650
    assert out["mo_discount_amount"] == 650
    assert out["total_ars"] == 6000 + 500 + 2000 - 650 + 3000


def test_cambiar_cantidad_y_material():
    out = calc_edit.apply_edit(_bd(), "mo-0", "set_qty", 2)
    assert out["mo_items"][0]["total"] == 2000
    out = calc_edit.apply_edit(out, "material", "set_qty", 5)
    assert out["material_total_bruto"] == 1250 and out["discount_amount"] == 62 and out["material_total"] == 1188
    assert out["total_usd"] == 1188
    out = calc_edit.apply_edit(out, "material", "set_price", 300)
    assert out["material_total_bruto"] == 1500 and out["total_usd"] == 1500 - 75


def test_eliminar_una_linea_la_saca_de_mo_y_del_total():
    out = calc_edit.apply_edit(_bd(), "mo-1", "delete")
    assert [i["description"] for i in out["mo_items"]] == ["Colocación", "Flete + toma medidas rosario"]
    for k, v in _expected(out).items():
        assert out[k] == v
    out = calc_edit.apply_edit(out, "sink-0", "delete")
    assert out["sinks"] == []
    assert out["total_ars"] == 4000 + 2000 - 400


def test_material_en_ars_suma_al_total_ars():
    out = calc_edit.apply_edit(_bd("ARS"), "material", "set_qty", 2)
    assert out["total_usd"] == 0
    for k, v in _expected(out).items():
        assert out[k] == v


def test_deshacer_una_linea_y_todas_vuelve_al_valor_calculado():
    bd = _bd()
    e1 = calc_edit.apply_edit(bd, "mo-0", "set_price", 1500)
    e2 = calc_edit.apply_edit(e1, "mo-1", "delete")
    e2 = calc_edit.apply_edit(e2, "sink-0", "set_qty", 2)
    r1 = calc_edit.restore_line(e2, "mo-1")
    assert [i["description"] for i in r1["mo_items"]][1] == "Agujero de anafe"
    assert r1["mo_items"][0]["unit_price"] == 1500  # la otra edición sigue
    r_all = calc_edit.restore_line(r1)
    for k in ("mo_items", "sinks", "total_ars", "total_usd", "material_total", "mo_discount_amount"):
        assert r_all[k] == bd[k], k
    assert "calc_edits" not in r_all


def test_editar_dos_veces_la_misma_linea_conserva_el_original():
    out = calc_edit.apply_edit(_bd(), "mo-0", "set_price", 1500)
    out = calc_edit.apply_edit(out, "mo-0", "set_price", 1800)
    line = next(l for l in calc_edit.build_lines(out) if l["key"] == "mo-0")
    assert line["original"] == {"qty": 4.0, "unitPrice": 1000, "total": 4000}
    assert line["edited"] and line["unitPrice"] == 1800 and line["total"] == 7200


def test_lineas_marcan_editada_eliminada_y_valor_original():
    out = calc_edit.apply_edit(_bd(), "mo-1", "delete")
    lines = {l["key"]: l for l in calc_edit.build_lines(out)}
    assert lines["mo-1"]["deleted"] and lines["mo-1"]["edited"]
    assert not lines["mo-0"]["edited"]
    assert lines["mo-2"]["section"] == "flete"


@pytest.mark.parametrize("key,action,value", [
    ("mo-9", "delete", None), ("mo-0", "set_price", -1), ("mo-0", "set_qty", None),
    ("mo-0", "set_qty", float("nan")), ("mo-0", "nope", 1), ("sobrante", "delete", None),
])
def test_ediciones_invalidas(key, action, value):
    with pytest.raises(calc_edit.InvalidEdit):
        calc_edit.apply_edit(_bd(), key, action, value)


def test_un_recalculo_posterior_deja_las_ediciones_obsoletas():
    edited = calc_edit.apply_edit(_bd(), "mo-0", "set_price", 1500)
    assert calc_edit.active_edits(edited) and not calc_edit.lost_edits(edited)
    recalculated = {**edited, **_bd()}  # calculate_quote reescribe los campos, calc_edits queda colgado
    assert calc_edit.active_edits(recalculated) == {}
    assert calc_edit.lost_edits(recalculated)
    # una edición nueva parte del cálculo de hoy, no de la base vieja
    again = calc_edit.apply_edit(recalculated, "mo-1", "delete")
    assert again["mo_items"][0]["unit_price"] == 1000


def test_edificio_y_sin_calculo_no_se_editan():
    with pytest.raises(calc_edit.InvalidEdit):
        calc_edit.apply_edit({**_bd(), "is_edificio": True}, "mo-0", "delete")
    with pytest.raises(calc_edit.InvalidEdit):
        calc_edit.apply_edit({}, "mo-0", "delete")


# ── endpoints ───────────────────────────────────────────────────────────────

async def _seed(db_session, bd=None, status=QuoteStatus.DRAFT):
    qid = str(uuid.uuid4())
    bd = bd or _bd()
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Silestone", status=status,
                         total_ars=bd.get("total_ars"), total_usd=bd.get("total_usd"), quote_breakdown=bd))
    await db_session.commit()
    return qid


async def _reload(db_session, qid):
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    return q


@pytest.mark.asyncio
async def test_endpoint_editar_recalcula_persiste_y_el_total_visible_es_consistente(client, db_session):
    qid = await _seed(db_session)
    r = await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "set_price", "value": 1500})
    assert r.status_code == 200, r.text
    body = r.json()
    q = await _reload(db_session, qid)
    assert q.total_ars == q.quote_breakdown["total_ars"] == 6000 + 500 + 2000 - 650 + 3000
    assert body["totals"]["ars"]["value"] == "$10.850,00"
    assert body["hasEdits"] and not body["editsLost"]
    assert next(l for l in body["lines"] if l["key"] == "mo-0")["edited"]
    # el GET devuelve lo mismo
    g = (await client.get(f"/api/quotes/{qid}/calculation")).json()
    assert g["totals"] == body["totals"] and g["hasEdits"]


@pytest.mark.asyncio
async def test_endpoint_eliminar_deshacer_y_deshacer_todo(client, db_session):
    original = _bd()
    qid = await _seed(db_session)
    r = await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-1", json={"action": "delete"})
    assert r.status_code == 200
    assert len(r.json()["labor"]["rows"]) == 1  # solo colocación (el flete va aparte)
    await client.patch(f"/api/quotes/{qid}/calculation/lines/sink-0", json={"action": "set_qty", "value": 2})
    r = await client.delete(f"/api/quotes/{qid}/calculation/lines/mo-1")
    assert r.status_code == 200 and len(r.json()["labor"]["rows"]) == 2
    r = await client.delete(f"/api/quotes/{qid}/calculation/lines/all")
    assert r.status_code == 200 and not r.json()["hasEdits"]
    q = await _reload(db_session, qid)
    assert q.quote_breakdown["total_ars"] == original["total_ars"] == q.total_ars
    assert q.quote_breakdown["mo_items"] == original["mo_items"]


@pytest.mark.asyncio
async def test_endpoint_errores(client, db_session):
    qid = await _seed(db_session)
    p = f"/api/quotes/{qid}/calculation/lines"
    assert (await client.patch(f"{p}/mo-9", json={"action": "delete"})).status_code == 404
    assert (await client.patch(f"{p}/mo-0", json={"action": "set_price", "value": -3})).status_code == 422
    assert (await client.patch(f"{p}/mo-0", json={"action": "set_price"})).status_code == 422
    assert (await client.delete(f"{p}/mo-0")).status_code == 422  # nada que deshacer
    assert (await client.patch("/api/quotes/no-existe/calculation/lines/mo-0", json={"action": "delete"})).status_code == 404
    sin = await _seed(db_session, bd={"dual_read_result": {}})
    assert (await client.patch(f"/api/quotes/{sin}/calculation/lines/mo-0", json={"action": "delete"})).status_code == 409


@pytest.mark.asyncio
async def test_editar_un_presupuesto_generado_lo_vuelve_a_borrador(client, db_session):
    qid = await _seed(db_session, status=QuoteStatus.VALIDATED)
    await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "set_qty", "value": 1})
    assert (await _reload(db_session, qid)).status == QuoteStatus.DRAFT


@pytest.mark.asyncio
async def test_un_presupuesto_enviado_no_se_edita_ni_cambia(client, db_session):
    qid = await _seed(db_session, status=QuoteStatus.SENT)
    before = (await _reload(db_session, qid)).total_ars
    p = f"/api/quotes/{qid}/calculation/lines/mo-0"
    r = await client.patch(p, json={"action": "set_qty", "value": 1})
    assert r.status_code == 409 and r.json()["detail"] == "presupuesto_enviado"
    assert (await client.delete(p)).status_code == 409
    q = await _reload(db_session, qid)
    assert q.status == QuoteStatus.SENT and q.total_ars == before


@pytest.mark.asyncio
async def test_cada_edicion_deja_evento_de_auditoria(client, db_session):
    from app.modules.observability.models import AuditEvent  # noqa: F401
    qid = await _seed(db_session)
    await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "delete"})
    await client.delete(f"/api/quotes/{qid}/calculation/lines/mo-0")
    rows = (await db_session.execute(select(AuditEvent).where(AuditEvent.quote_id == qid))).scalars().all()
    types = [r.event_type for r in rows]
    assert "calc.line_edited" in types and "calc.line_restored" in types


@pytest.mark.asyncio
async def test_motivo_de_la_correccion_se_guarda_con_el_feedback_existente(client, db_session):
    qid = await _seed(db_session)
    ok = {"action": "calc_edit", "reason": "precio_distinto", "piece_id": "mo-0", "piece_label": "Colocación",
          "before": {"unitPrice": 1000}, "after": {"unitPrice": 1500}}
    assert (await client.post(f"/api/quotes/{qid}/despiece-feedback", json=ok)).status_code == 200
    assert (await client.post(f"/api/quotes/{qid}/despiece-feedback", json={**ok, "reason": "leyo_mal"})).status_code == 422
    q = await _reload(db_session, qid)
    assert q.quote_breakdown["correction_feedback"][0]["action"] == "calc_edit"


@pytest.mark.asyncio
async def test_cambiar_el_despiece_descarta_las_ediciones_y_lo_deja_auditado(client, db_session):
    from app.modules.observability.models import AuditEvent
    bd = {**_bd(), "measurements_confirmed": True, "verified_context": {"x": 1}, "dual_read_result": {"sectores": [{
        "id": "s1", "tipo": "cocina", "tramos": [{
            "id": "t1", "descripcion": "Mesada", "largo_m": {"valor": 1.6, "status": "CONFIRMADO"},
            "ancho_m": {"valor": 0.6, "status": "CONFIRMADO"}, "m2": {"valor": 0.96, "status": "CONFIRMADO"},
            "zocalos": [], "frentin": [], "regrueso": []}]}]}}
    qid = await _seed(db_session, bd=bd)
    await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "delete"})
    r = await client.patch(f"/api/quotes/{qid}/pieces/t1", json={"width_mm": 1700})
    assert r.status_code == 200, r.text
    q = await _reload(db_session, qid)
    assert "calc_edits" not in q.quote_breakdown
    rows = (await db_session.execute(select(AuditEvent).where(AuditEvent.quote_id == qid))).scalars().all()
    assert "calc.edits_discarded" in [x.event_type for x in rows]


# ── el PDF y el Excel salen con las líneas editadas ──────────────────────────

@pytest.mark.asyncio
async def test_el_excel_y_el_pdf_salen_con_las_lineas_editadas():
    import shutil
    import zipfile
    from app.modules.agent.router import _build_regenerate_doc_data
    from app.modules.agent.tools.document_tool import OUTPUT_DIR, generate_documents

    bd = calc_edit.apply_edit(_bd(), "mo-0", "set_price", 1777)
    bd = calc_edit.apply_edit(bd, "mo-1", "delete")
    bd["sectors"] = [{"label": "Cocina", "pieces": ["2.00 × 0.60 Mesada"]}]
    bd["client_name"], bd["project"] = "Cliente Test", "Cocina"
    q = Quote(id="x", client_name="Cliente Test", project="Cocina", notes=None, total_ars=bd["total_ars"], total_usd=bd["total_usd"])
    doc_data = _build_regenerate_doc_data(q, bd)
    assert doc_data["total_ars"] == bd["total_ars"] and len(doc_data["mo_items"]) == 2

    qid = "test-calc-edit-docs"
    try:
        res = await generate_documents(qid, doc_data)
        assert res["ok"]
        xlsx = next((OUTPUT_DIR / qid).glob("*.xlsx"))
        with zipfile.ZipFile(xlsx) as z:
            text = " ".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith(".xml"))
        assert "Agujero de anafe" not in text  # la línea eliminada no sale
        assert "Colocación" in text
        assert "1777" in text  # precio unitario editado (el total de la línea es fórmula cant × precio)
        assert next((OUTPUT_DIR / qid).glob("*.pdf")).stat().st_size > 0
    finally:
        shutil.rmtree(OUTPUT_DIR / qid, ignore_errors=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("currency", ["USD", "ARS"])
async def test_con_el_material_eliminado_pdf_y_excel_omiten_el_bloque_y_coinciden_en_el_total(currency):
    """Material en 0 m²: ni el PDF ni el Excel imprimen material ni su descuento, y ambos
    muestran el mismo total que el breakdown (el Excel traía el material de ejemplo del template)."""
    import re
    import shutil
    import zipfile
    import pdfplumber
    from app.modules.agent.router import _build_regenerate_doc_data
    from app.modules.agent.tools.document_tool import OUTPUT_DIR, _fmt_ars, generate_documents

    bd = calc_edit.apply_edit(_bd(currency), "material", "delete")
    bd["sectors"] = [{"label": "Cocina", "pieces": ["2.00 × 0.60 Mesada"]}]
    bd["client_name"], bd["project"] = "Cliente Test", "Cocina"
    q = Quote(id="x", client_name="Cliente Test", project="Cocina", notes=None, total_ars=bd["total_ars"], total_usd=bd["total_usd"])
    qid = f"test-calc-edit-sin-material-{currency}"
    try:
        res = await generate_documents(qid, _build_regenerate_doc_data(q, bd))
        assert res["ok"], res
        with zipfile.ZipFile(next((OUTPUT_DIR / qid).glob("*.xlsx"))) as z:
            sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8", "ignore")
        with pdfplumber.open(next((OUTPUT_DIR / qid).glob("*.pdf"))) as pdf:
            pdf_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        xl_text = re.sub(r"<[^>]+>", " ", sheet)
        total = _fmt_ars(bd["total_ars"])
        for name, text in (("pdf", pdf_text), ("excel", xl_text)):
            assert "Silestone" not in text and "SILESTONE" not in text, name
            assert "Descuento 5%" not in text, name  # el descuento del material no queda huérfano
            assert "3.733" not in text and "USD519" not in text, name  # valores de ejemplo del template
            assert total in text, name  # mismo total que el breakdown
        assert "Colocación" in pdf_text and "Colocación" in xl_text
    finally:
        shutil.rmtree(OUTPUT_DIR / qid, ignore_errors=True)


def test_una_cantidad_corregida_no_se_filtra_a_las_opciones_del_recalculo():
    from app.modules.quote_engine.recalc_options import current_options

    bd = _bd()
    bd["mo_items"].append({"description": "Agujero toma corriente", "quantity": 3, "unit_price": 100, "base_price": 83, "total": 300})
    bd.update(compute_mo_totals(bd["mo_items"], bd["sinks"], 10, "USD", bd["material_total"], 0))
    edited = calc_edit.apply_edit(bd, "mo-3", "set_qty", 1)
    edited = calc_edit.apply_edit(edited, "sink-0", "set_qty", 2)
    assert current_options(edited)["tomas_qty"] == 1  # lo que NO hay que usar para recalcular
    clean = current_options(calc_edit.without_edits(edited))
    assert clean["tomas_qty"] == 3 and clean["pileta_qty"] == 1
    assert calc_edit.without_edits(bd) is bd  # sin ediciones, no copia nada


def test_tope_de_valores_y_material_eliminado_sin_sobrante():
    with pytest.raises(calc_edit.InvalidEdit):
        calc_edit.apply_edit(_bd(), "mo-0", "set_price", 1e300)
    bd = _bd()
    bd.update(sobrante_m2=1.0, sobrante_total=250)
    bd.update(compute_mo_totals(bd["mo_items"], bd["sinks"], 10, "USD", bd["material_total"], 250))
    out = calc_edit.apply_edit(bd, "material", "delete")
    assert out["sobrante_total"] == 0 and out["total_usd"] == 0
    assert calc_edit.restore_line(out)["total_usd"] == bd["total_usd"]


@pytest.mark.asyncio
async def test_cambiar_una_opcion_descarta_las_ediciones_y_la_pantalla_avisa(client, db_session):
    """Bug hallado recorriendo el paso 4 contra el backend real: PATCH /options recalculaba, borraba
    `calc_edits` y `editsLost` quedaba en False → pérdida silenciosa."""
    import copy
    from app.modules.quote_engine.calculator import calculate_quote
    from tests.test_quote_options_endpoint import _card
    from tests.test_recalc_options import SILESTONE

    r = calculate_quote(copy.deepcopy(SILESTONE))
    qid = await _seed(db_session, bd={**r, "dual_read_result": _card()})
    base = r["total_ars"]
    await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "set_price", "value": 99999})
    assert (await client.get(f"/api/quotes/{qid}/calculation")).json()["hasEdits"]

    out = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert out.status_code == 200, out.text
    assert out.json()["edits_discarded"] is True
    g = (await client.get(f"/api/quotes/{qid}/calculation")).json()
    assert g["editsLost"] and not g["hasEdits"]
    assert all(not l["edited"] for l in g["lines"])
    q = await _reload(db_session, qid)
    assert q.total_ars == q.quote_breakdown["total_ars"] == base - 43097  # valor calculado, sin lo editado

    # una corrección nueva parte del cálculo de hoy y apaga el aviso
    await client.patch(f"/api/quotes/{qid}/calculation/lines/mo-0", json={"action": "set_qty", "value": 3})
    g = (await client.get(f"/api/quotes/{qid}/calculation")).json()
    assert g["hasEdits"] and not g["editsLost"]
