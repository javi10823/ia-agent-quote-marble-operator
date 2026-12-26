"""Lo contestado por ambiente se guarda al tocar y pasa a los otros presupuestos del pedido que tienen ese ambiente."""
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.text_parser import parsed_pieces_to_card


def _pieza(desc, largo, prof, amb):
    return {"description": desc, "largo": largo, "prof": prof, "ambiente": amb}


def _bd(piezas):
    return {"dual_read_result": parsed_pieces_to_card({"pieces": piezas})}


COCINA_ISLA = [_pieza("Mesada cocina", 2.0, 0.6, "cocina"), _pieza("Mesada isla", 2.0, 1.0, "isla")]
VANITORY = [_pieza("Vanitory", 1.2, 0.55, "baño")]


async def _seed(db):
    db.add_all([
        Quote(id="a", client_name="X", project="Cocina + Isla opción 1", material="SILESTONE BLANCO NORTE",
              status=QuoteStatus.DRAFT, quote_breakdown=_bd(COCINA_ISLA)),
        Quote(id="b", client_name="X", project="Cocina + Isla opción 2", material="GRANITO BLANCO DALLAS",
              status=QuoteStatus.DRAFT, quote_breakdown=_bd(COCINA_ISLA), parent_quote_id="a", quote_kind="obra_material"),
        Quote(id="c", client_name="X", project="Vanitory opción 1", material="MARMOL CARRARA EXTRA",
              status=QuoteStatus.DRAFT, quote_breakdown=_bd(VANITORY), parent_quote_id="a", quote_kind="obra_material"),
    ])
    await db.commit()


async def _bd_de(db, qid):
    q = (await db.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db.refresh(q)
    return q.quote_breakdown or {}


async def test_se_guarda_al_tocar_y_pasa_al_hermano_que_tiene_ese_ambiente(client, db_session):
    await _seed(db_session)
    r = await client.patch("/api/quotes/a/context/ambientes", json={"ambientes": [
        {"clave": "cocina", "pileta": "Empotrada", "zocalo": "Sí, 5 cm"}, {"clave": "isla", "anafe": False}]})
    assert r.status_code == 200, r.text
    a = (await _bd_de(db_session, "a"))["servicios_por_ambiente"]
    assert a["cocina"] == {"pileta": "Empotrada", "zocalo": "Sí, 5 cm"} and a["isla"] == {"anafe": False}
    b = (await _bd_de(db_session, "b"))["servicios_por_ambiente"]
    assert b["cocina"]["pileta"] == "Empotrada" and b["isla"]["anafe"] is False
    assert "b" in r.json()["presupuestos_actualizados"]


async def test_el_vanitory_no_recibe_lo_de_cocina_ni_isla(client, db_session):
    await _seed(db_session)
    await client.patch("/api/quotes/a/context/ambientes", json={"ambientes": [{"clave": "cocina", "pileta": "Empotrada"}]})
    c = await _bd_de(db_session, "c")
    assert "cocina" not in (c.get("servicios_por_ambiente") or {})


async def test_lo_ya_contestado_en_el_hermano_no_se_pisa(client, db_session):
    await _seed(db_session)
    await client.patch("/api/quotes/b/context/ambientes", json={"ambientes": [{"clave": "cocina", "pileta": "De apoyo"}]})
    await client.patch("/api/quotes/a/context/ambientes", json={"ambientes": [{"clave": "cocina", "pileta": "Empotrada"}]})
    assert (await _bd_de(db_session, "b"))["servicios_por_ambiente"]["cocina"]["pileta"] == "De apoyo"


async def test_presupuesto_inexistente_da_404(client):
    r = await client.patch("/api/quotes/nada/context/ambientes", json={"ambientes": [{"clave": "cocina", "pileta": "Empotrada"}]})
    assert r.status_code == 404
