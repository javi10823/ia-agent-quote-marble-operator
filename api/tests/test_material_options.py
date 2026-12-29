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


async def test_la_opcion_hereda_lo_que_se_saco_de_la_base(db_session):
    base = Quote(id="q0", client_name="C", project="P", material="A", status="draft", messages=[])
    hija = Quote(id="q1", client_name="C", project="P", material="B", status="draft", messages=[],
                 comparison_group_id="q0", total_ars=1)
    db_session.add_all([base, hija])
    await db_session.commit()
    sacado = {"mo_quitados": {"agujero y pegado pileta": ""}}
    await resync_option_quotes(db_session, base, {"material": "A"}, sacado, calculate=_calc)
    creadas, _ = await create_option_quotes(db_session, base, {"material": "A"}, sacado, ["C"], calculate=_calc)
    await db_session.commit()
    await db_session.refresh(hija)
    nueva = (await db_session.execute(select(Quote).where(Quote.id == creadas[0]["id"]))).scalar_one()
    assert hija.quote_breakdown["mo_quitados"] == nueva.quote_breakdown["mo_quitados"] == sacado["mo_quitados"]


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


from app.modules.quote_engine.material_options import detect_all_options, options_from_material_field


def test_campo_material_del_contexto_acepta_varias_opciones():
    assert options_from_material_field("Purastone Prima / Purastone Blanco Paloma / Travertino") == [
        "Purastone Prima", "Purastone Blanco Paloma", "Travertino"]
    assert options_from_material_field("Granito Gris Mara, 20 mm") == []  # la coma no separa
    assert options_from_material_field("Silestone Blanco Norte") == []


def test_detecta_en_el_contexto_confirmado_antes_que_en_el_brief():
    bd = {"verified_context_analysis": {"data_known": [{"field": "Material", "value": "Dekton Kelya / Neolith Estatuario"}]}}
    assert detect_all_options("opción 1: A\nopción 2: B", "", bd) == ["Dekton Kelya", "Neolith Estatuario"]


def test_detecta_en_el_brief_sin_contexto():
    assert detect_all_options("cotizar en opción 1: Silestone X, opción 2: Dekton Y", "", {}) == ["Silestone X", "Dekton Y"]


from app.modules.quote_engine.material_options import resync_option_quotes


async def test_recalcular_la_base_actualiza_solo_las_opciones_en_borrador(db_session):
    base = Quote(id="s0", client_name="C", project="P", material="A", status="draft", messages=[])
    h1 = Quote(id="s1", client_name="C", project="P", material="B", status="draft", messages=[],
               comparison_group_id="s0", total_ars=1)
    h2 = Quote(id="s2", client_name="C", project="P", material="D", status="draft", messages=[],
               comparison_group_id="s0", total_ars=1, pdf_url="/x.pdf")
    db_session.add_all([base, h1, h2])
    await db_session.commit()
    n = await resync_option_quotes(db_session, base, {"material": "A"}, {}, calculate=_calc)
    await db_session.commit()
    assert n == 1
    await db_session.refresh(h1); await db_session.refresh(h2)
    assert h1.total_ars == 100 and h2.total_ars == 1


def test_no_confunde_espesores_ni_materiales_por_sector_con_opciones():
    assert options_from_material_field("Silestone Blanco Norte 20/30 mm") == []
    assert options_from_material_field("Silestone (cocina) / Granito Gris Mara (lavadero)") == []


def test_el_nombre_de_la_opcion_corta_donde_termina_el_material():
    t = "opción 1: Silestone Blanco Norte. Zócalo 5cm, opción 2: Dekton Kelya. Zócalo 5cm, pileta Johnson"
    assert detect_option_materials(t) == ["Silestone Blanco Norte", "Dekton Kelya"]


async def test_resync_no_pisa_una_opcion_con_ediciones_propias(db_session):
    base = Quote(id="e0", client_name="C", project="P", material="A", status="draft", messages=[])
    h = Quote(id="e1", client_name="C", project="P", material="B", status="draft", messages=[],
              comparison_group_id="e0", total_ars=1, change_history=[{"action": "patch_quote_mo"}])
    db_session.add_all([base, h])
    await db_session.commit()
    assert await resync_option_quotes(db_session, base, {"material": "A"}, {}, calculate=_calc) == 0


def test_no_toma_condiciones_de_pago_ni_zocalos_por_materiales():
    assert detect_option_materials("opción 1: con zócalo, opción 2: sin zócalo") == []
    assert detect_option_materials("opción 1: contado, opción 2: 3 cuotas") == []
    assert options_from_material_field("A definir / a confirmar") == []


def test_un_material_confirmado_en_el_contexto_desactiva_las_opciones_del_brief():
    bd = {"verified_context_analysis": {"data_known": [{"field": "Material", "value": "Purastone Prima"}]}}
    assert detect_all_options("opción 1: A\nopción 2: B", "", bd) == []


def test_opciones_en_una_sola_linea_con_guiones_bajos_del_plano():
    from app.modules.quote_engine.material_options import detect_option_materials
    t = "COTIZAR EN: _ opción 1: PURASTONE PRIMA _ opción 2: PURASTONE blanco paloma _opción 3: TRAVERTINO"
    assert detect_option_materials(t) == ["PURASTONE PRIMA", "PURASTONE blanco paloma", "TRAVERTINO"]
