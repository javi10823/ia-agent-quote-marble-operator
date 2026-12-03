"""Plano que pide varias opciones de material: un presupuesto independiente por opción."""
from sqlalchemy import select

from app.models.quote import Quote
from app.modules.quote_engine.material_options import create_option_quotes, detect_option_materials

NOTAS = "COTIZAR EN: opción 1: PURASTONE PRIMA, opción 2: PURASTONE blanco paloma, opción 3: TRAVERTINO"


def test_detecta_las_opciones_en_orden():
    assert detect_option_materials(NOTAS) == ["PURASTONE PRIMA", "PURASTONE blanco paloma", "TRAVERTINO"]


def test_una_sola_opcion_o_sin_opciones_no_dispara():
    assert detect_option_materials("opción 1: Silestone Blanco Norte") == []
    assert detect_option_materials("cocina en silestone y lavadero en granito") == []
    assert detect_option_materials(None) == []


def _calc(inp):
    if inp["material"].upper().startswith("TRAVERTINO"):
        return {"ok": False, "error": "no está en catálogo"}
    return {"ok": True, "material_name": inp["material"].upper(), "total_ars": 100, "total_usd": 0}


async def test_crea_una_por_opcion_sin_hijos_y_salta_la_que_no_esta_en_catalogo(db_session):
    base = Quote(id="b1", client_name="Cliente", project="Cocina", material="PURASTONE PRIMA", status="draft", messages=[])
    db_session.add(base)
    await db_session.commit()
    bd = {"material_name": "PURASTONE PRIMA", "dual_read_result": {"sectores": []}}
    creadas, salteadas = await create_option_quotes(
        db_session, base, {"material": "PURASTONE PRIMA", "pieces": []}, bd,
        detect_option_materials(NOTAS), calculate=_calc,
    )
    await db_session.commit()
    assert [c["material"] for c in creadas] == ["PURASTONE BLANCO PALOMA"]
    assert salteadas == ["TRAVERTINO"]
    q = (await db_session.execute(select(Quote).where(Quote.id == creadas[0]["id"]))).scalar_one()
    assert q.parent_quote_id is None  # independiente: borrar uno no borra los otros
    assert q.comparison_group_id == "b1" and q.quote_kind == "obra_material"
    assert q.quote_breakdown["dual_read_result"] == {"sectores": []}


async def test_el_selector_de_variantes_lista_el_grupo_sin_parent(client, db_session):
    for i, m in enumerate(["PURASTONE PRIMA", "PURASTONE BLANCO PALOMA"]):
        db_session.add(Quote(id=f"g{i}", client_name="C", project="P", material=m, status="draft", messages=[],
                             quote_kind="obra_material", comparison_group_id="g0"))
    await db_session.commit()
    r = await client.get("/api/quotes/g1/compare")
    assert r.status_code == 200
    assert {q["id"] for q in r.json()["quotes"]} == {"g0", "g1"}


async def test_reintentar_no_duplica_las_opciones(db_session):
    base = Quote(id="r1", client_name="C", project="P", material="PURASTONE PRIMA", status="draft", messages=[])
    db_session.add(base)
    await db_session.commit()
    bd = {"material_name": "PURASTONE PRIMA"}
    ops = ["PURASTONE PRIMA", "PURASTONE blanco paloma"]
    c1, _ = await create_option_quotes(db_session, base, {"material": "x"}, bd, ops, calculate=_calc)
    await db_session.commit()
    c2, _ = await create_option_quotes(db_session, base, {"material": "x"}, bd, ops, calculate=_calc)
    await db_session.commit()
    assert len(c1) == 1 and c2 == []
