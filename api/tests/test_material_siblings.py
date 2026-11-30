"""Un presupuesto por material: los hermanos se crean con su propio brief, despiece y contexto."""
from sqlalchemy import select

from app.models.quote import Quote
from app.modules.agent.material_siblings import create_material_siblings
from app.modules.quote_engine.piece_review import plan_warnings
from tests.test_brief_splitter import TEXT, _ok_data, LINES
from app.modules.quote_engine.brief_splitter import build_split


async def _parse(text, material, project):
    if "O340L" in text and "BOOM" in project:
        raise RuntimeError("boom")
    return {"sectores": [{"tramos": [{"largo_m": 1.6}]}], "material_principal": material, "_t": text}


async def _ctx(text, quote, card, cfg):
    return {"ok": True, "material": quote["material"], "project": quote["project"]}


def _info(text):
    return {"client_name": "Estudio Prueba", "material": None}


async def test_crea_un_presupuesto_por_cada_material_restante(db_session):
    sp = build_split(LINES, _ok_data())
    db_session.add(Quote(id="base-1", client_name="Estudio Prueba", project="Cocina", status="draft", messages=[]))
    await db_session.commit()
    created, failed = await create_material_siblings(
        db_session, sp, {"id": "base-1", "client_name": "Estudio Prueba", "project": "Cocina", "localidad": "Funes"},
        original_text=TEXT, parse_card=_parse, build_context=_ctx, extract_info=_info, cfg={},
    )
    await db_session.commit()
    assert failed == [] and [c["nombre"] for c in created] == ["Lavadero", "Baño suite"]
    rows = (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "base-1"))).scalars().all()
    assert len(rows) == 2
    lav = next(r for r in rows if r.project == "Lavadero")
    assert lav.material == "Granito Gris Mara" and lav.localidad == "Funes" and lav.quote_kind == "obra_material"
    assert lav.quote_breakdown["brief_original"] == TEXT
    assert lav.quote_breakdown["dual_read_result"]["_t"] == sp.section_text(1)
    assert "Luxor" not in lav.quote_breakdown["dual_read_result"]["_t"]
    assert lav.messages[1]["content"].startswith("__CONTEXT_ANALYSIS__")


async def test_una_seccion_que_falla_se_informa_y_no_frena_las_otras(db_session):
    sp = build_split(LINES, _ok_data())
    sp.secciones[1].nombre = "BOOM lavadero"
    db_session.add(Quote(id="base-2", client_name="X", project="Cocina", status="draft", messages=[]))
    await db_session.commit()
    created, failed = await create_material_siblings(
        db_session, sp, {"id": "base-2", "client_name": "X", "project": "Cocina"},
        original_text=TEXT, parse_card=_parse, build_context=_ctx, extract_info=_info, cfg={},
    )
    assert [c["nombre"] for c in created] == ["Baño suite"] and failed == ["BOOM lavadero"]


def test_el_despiece_avisa_de_los_otros_presupuestos():
    w = plan_warnings({"otros_presupuestos": [{"material": "Granito Gris Mara"}, {"material": "Purastone"}],
                       "otros_presupuestos_fallidos": ["Baño"]})
    assert any("Granito Gris Mara" in x and "Variantes" in x for x in w)
    assert any("No se pudo armar" in x and "Baño" in x for x in w)


def test_el_hermano_avisa_que_el_flete_va_en_el_principal():
    w = plan_warnings({"flete_en_principal": True})
    assert any("flete" in x.lower() and "principal" in x.lower() for x in w)
