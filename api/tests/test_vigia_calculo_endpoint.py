"""El vigía en el cálculo: GET /calculation y las correcciones a mano devuelven `alertas`; nunca bloquean nada."""
import math
import uuid

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.calculator import compute_mo_totals
from tests.test_calc_edit import _bd

MATERIAL = "Silestone Blanco Norte"


def _precio_cat() -> int:
    """Precio de catálogo con IVA, calculado acá de forma independiente (USD: floor(base × 1,21))."""
    from app.modules.agent.tools.catalog_tool import _load_catalog

    base = next(i["price_usd"] for i in _load_catalog("materials-silestone") if i["sku"] == "SILESTONENORTE")
    return math.floor(base * 1.21)


def _breakdown(precio: float) -> dict:
    bd = _bd()
    bd["material_name"] = MATERIAL
    bd["material_currency"] = "USD"
    bd["material_price_unit"] = precio
    # Totales coherentes con el precio (el PDF valida que cierren).
    bruto = round(bd["material_m2"] * precio)
    disc = round(bruto * bd["discount_pct"] / 100)
    bd.update(material_total_bruto=bruto, discount_amount=disc, material_total=bruto - disc)
    bd.update(compute_mo_totals(bd["mo_items"], bd["sinks"], bd["mo_discount_pct"], "USD", bruto - disc, 0))
    return bd


async def _seed(db_session, precio, status=QuoteStatus.DRAFT):
    qid = str(uuid.uuid4())
    bd = _breakdown(precio)
    db_session.add(Quote(id=qid, client_name="C", project="P", material=MATERIAL, status=status,
                         total_ars=bd.get("total_ars"), total_usd=bd.get("total_usd"), quote_breakdown=bd))
    await db_session.commit()
    return qid


def _codigos(resp):
    return [a["codigo"] for a in resp.json()["alertas"]]


@pytest.mark.asyncio
async def test_precio_40_por_ciento_arriba_avisa(client, db_session):
    qid = await _seed(db_session, round(_precio_cat() * 1.4))
    r = await client.get(f"/api/quotes/{qid}/calculation")
    assert r.status_code == 200, r.text
    assert "PRECIO_CATALOGO" in _codigos(r)
    assert "más que en el catálogo" in next(a for a in r.json()["alertas"] if a["codigo"] == "PRECIO_CATALOGO")["texto"]


@pytest.mark.asyncio
async def test_precio_5_por_ciento_arriba_no_avisa(client, db_session):
    qid = await _seed(db_session, round(_precio_cat() * 1.05))
    assert "PRECIO_CATALOGO" not in _codigos(await client.get(f"/api/quotes/{qid}/calculation"))


@pytest.mark.asyncio
async def test_precio_igual_al_catalogo_con_iva_no_avisa(client, db_session):
    # Si se comparara contra el precio SIN IVA (÷1,21) daría ~21 % de diferencia y avisaría de más.
    qid = await _seed(db_session, _precio_cat())
    assert _codigos(await client.get(f"/api/quotes/{qid}/calculation")) == []


@pytest.mark.asyncio
async def test_set_price_del_material_40_por_ciento_arriba_avisa_en_la_respuesta_de_la_edicion(client, db_session):
    qid = await _seed(db_session, _precio_cat())
    assert _codigos(await client.get(f"/api/quotes/{qid}/calculation")) == []
    r = await client.patch(f"/api/quotes/{qid}/calculation/lines/material",
                           json={"action": "set_price", "value": round(_precio_cat() * 1.4)})
    assert r.status_code == 200, r.text
    assert "PRECIO_CATALOGO" in _codigos(r)
    assert "PRECIO_CATALOGO" in _codigos(await client.get(f"/api/quotes/{qid}/calculation"))
    # y se va al volver al precio del catálogo
    r = await client.patch(f"/api/quotes/{qid}/calculation/lines/material", json={"action": "set_price", "value": _precio_cat()})
    assert "PRECIO_CATALOGO" not in _codigos(r)


@pytest.mark.asyncio
async def test_material_fuera_de_catalogo_no_avisa_precio_ni_rompe(client, db_session):
    qid = await _seed(db_session, 9999)
    from sqlalchemy import update
    bd = _breakdown(9999)
    bd["material_name"] = "Zzz material inexistente 123"
    await db_session.execute(update(Quote).where(Quote.id == qid).values(quote_breakdown=bd))
    await db_session.commit()
    r = await client.get(f"/api/quotes/{qid}/calculation")
    assert r.status_code == 200 and r.json()["alertas"] == []


@pytest.mark.asyncio
async def test_el_aviso_no_bloquea_generar_el_pdf(client, db_session, monkeypatch):
    qid = await _seed(db_session, round(_precio_cat() * 1.4))
    assert "PRECIO_CATALOGO" in _codigos(await client.get(f"/api/quotes/{qid}/calculation"))
    llamadas = []

    async def _fake_generate(quote_id, data):
        llamadas.append(quote_id)
        return {"ok": True, "pdf_url": "/x.pdf", "excel_url": "/x.xlsx", "filename_base": "x"}

    monkeypatch.setattr("app.modules.agent.tools.document_tool.generate_documents", _fake_generate)
    r = await client.post(f"/api/quotes/{qid}/generate")
    assert llamadas == [qid], r.text   # llegó a generar el PDF pese al aviso
    assert r.status_code not in (409, 422), r.text
