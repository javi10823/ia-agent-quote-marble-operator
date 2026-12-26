"""Lista de materiales en el Paso 2: sugerencias, materiales extra y un presupuesto por material."""
import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus

CARD = {"sectores": [{"id": "s1", "tipo": "bano", "tramos": [{"descripcion": "vanitory", "largo_m": {"valor": 1.0}, "ancho_m": {"valor": 0.55}}]}]}
CTX = {"fields": [{"field": "Material", "value": "Blanco liso", "candidatos": ["Silestone Blanco Norte", "Purastone Blanco Paloma"]}]}


def _quote(qid="lm1", **kw):
    base = dict(id=qid, client_name="Juan", project="Baño", material="Silestone Blanco Norte", localidad="Rosario",
                status=QuoteStatus.DRAFT, messages=[],
                quote_breakdown={"dual_read_result": CARD, "brief_original": "vanitory 1 x 0,55 en dos blancos lisos",
                                 "context_analysis_pending": CTX})
    base.update(kw)
    return Quote(**base)


BODY = {"client_name": "Juan", "project": "Baño", "material": "Silestone Blanco Norte", "localidad": "Rosario",
        "pileta": "No lleva", "zocalo": "No lleva", "colocacion": True, "anafe": False, "tipo_obra": "particular"}


@pytest.mark.asyncio
async def test_sugerencias_traen_materiales_del_catalogo(client):
    r = await client.get("/api/materials/suggest", params={"q": "silestone blanco norte"})
    assert r.status_code == 200
    assert any("blanco norte" in o.lower() for o in r.json()["opciones"])
    assert (await client.get("/api/materials/suggest", params={"q": "a"})).json() == {"opciones": []}


@pytest.mark.asyncio
async def test_confirmar_con_un_material_extra_crea_otro_presupuesto_con_las_mismas_piezas(client, db_session):
    db_session.add(_quote())
    await db_session.commit()
    r = await client.post("/api/quotes/lm1/context/confirm", json={**BODY, "materiales_extra": ["Purastone Blanco Paloma"]})
    assert r.status_code == 200, r.text
    hechos = r.json()["materiales_creados"]
    assert len(hechos) == 1 and "paloma" in hechos[0]["material"].lower()
    hijo = (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "lm1"))).scalars().all()
    assert len(hijo) == 1
    h = hijo[0]
    assert h.quote_kind == "obra_material" and h.status == QuoteStatus.DRAFT
    assert h.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["descripcion"] == "vanitory"
    assert h.quote_breakdown["dual_read_result"]["flete_en_principal"] is False
    assert h.localidad == "Rosario"
    # el contexto del clon muestra SU material, sin los candidatos del otro
    campo = h.quote_breakdown["context_analysis_pending"]["fields"][0]
    assert "paloma" in campo["value"].lower() and "candidatos" not in campo


@pytest.mark.asyncio
async def test_no_crea_un_material_que_el_pedido_ya_tiene(client, db_session):
    db_session.add(_quote())
    await db_session.commit()
    r = await client.post("/api/quotes/lm1/context/confirm", json={**BODY, "materiales_extra": ["Silestone Blanco Norte"]})
    assert r.status_code == 200 and r.json()["materiales_creados"] == []
    assert (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "lm1"))).scalars().all() == []


@pytest.mark.asyncio
async def test_reconfirmar_no_duplica(client, db_session):
    db_session.add(_quote())
    await db_session.commit()
    body = {**BODY, "materiales_extra": ["Purastone Blanco Paloma"]}
    await client.post("/api/quotes/lm1/context/confirm", json=body)
    r = await client.post("/api/quotes/lm1/context/confirm", json=body)
    assert r.status_code == 200 and r.json()["materiales_creados"] == []
    assert len((await db_session.execute(select(Quote).where(Quote.parent_quote_id == "lm1"))).scalars().all()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("malo", ["cuarzo blanco con brillitos", "algo inventado xyz", "granito gris mara, travertino"])
async def test_un_extra_que_no_es_del_catalogo_se_rechaza_y_no_crea_nada(client, db_session, malo):
    db_session.add(_quote())
    await db_session.commit()
    r = await client.post("/api/quotes/lm1/context/confirm", json={**BODY, "materiales_extra": [malo]})
    assert r.status_code == 422
    assert any(f["campo"] == "materiales_extra" for f in r.json()["detail"]["faltantes"])
    assert (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "lm1"))).scalars().all() == []


@pytest.mark.asyncio
async def test_mas_de_cuatro_extras_no_se_aceptan(client, db_session):
    db_session.add(_quote())
    await db_session.commit()
    r = await client.post("/api/quotes/lm1/context/confirm", json={**BODY, "materiales_extra": ["a"] * 5})
    assert r.status_code == 422
