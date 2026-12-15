"""Paso 2 por ambiente · PR 1: el splitter reparte por ambiente, el ambiente sin medidas no se pierde y la obra es la del pedido.

Brief real de Javi (15/12): cocina + isla en dos materiales y un vanitory con «dos opciones de mármol». El bug: la línea
con las medidas de la cocina caía en las líneas comunes y se copiaba al texto del vanitory. Los modelos van con dobles:
`parse_card` y `build_context` no llaman a nada de afuera."""
import re

import pytest
from sqlalchemy import select

from app.models.quote import Quote
from app.modules.agent.material_siblings import (
    ambiente_bd, card_sin_medidas, create_material_siblings, obra_del_pedido,
)
from app.modules.quote_engine import brief_splitter as bs
from app.modules.quote_engine.brief_splitter import build_split
from app.modules.quote_engine.context_requirements import (
    ambientes_del_quote, ambientes_en_linea, contexto_por_ambiente_config, numeros_opciones, obra_por_defecto,
)

BRIEF = """Cliente: Javi test · Ambiente: Cocina · Plazo: 15 días

cocina e isla en silestone blanco norte o algún granito blanco
medidas mesada de cocina de 2,60 x 0,60 e isla de 2,00 x 1,00
vanitory dos opciones de mármol barato
con colocación a Rosario"""


def _extract(text):
    from app.modules.agent.agent import _extract_quote_info
    return _extract_quote_info(text)


async def _parse(text, material, project):
    # el doble de prueba: lee medidas solo si el texto trae «N x N»; si no, no hay card (como el parser real)
    if not re.search(r"\d\s*x\s*\d", text):
        return None
    return {"sectores": [{"id": "sector_1", "tipo": "cocina",
                          "tramos": [{"id": "t1", "descripcion": "Mesada cocina", "largo_m": {"valor": 2.6}}]}],
            "source": "TEXT", "_t": text}


async def _ctx(text, quote, card, cfg):
    # el análisis encontró la localidad en el brief y adivinó una obra con el chip (que no se tiene que usar)
    return {"data_known": [{"field": "Localidad", "value": "Rosario", "source": "brief"},
                           {"field": "Proyecto", "value": "Cocina", "source": "brief"}]}


def test_el_brief_real_da_cuatro_presupuestos_y_el_bano_no_recibe_la_cocina():
    sp = bs.alternativas_por_linea(BRIEF)
    assert sp is not None
    assert [(s.ambiente_clave, s.orden_material, s.elegir_material) for s in sp.secciones] == [
        ("cocina", 0, False), ("cocina", 1, False), ("bano", 0, True), ("bano", 1, True)]
    assert [s.ambiente_etiqueta for s in sp.secciones] == ["Cocina", "Cocina", "Baño", "Baño"]
    assert [s.ambiente_orden for s in sp.secciones] == [1, 1, 2, 2]
    assert not any("Material opción" in s.nombre for s in sp.secciones)
    for i in (2, 3):
        t = sp.section_text(i)
        assert "2,60" not in t and "isla" not in t and "vanitory" in t
        assert "dos opciones" not in t  # cada presupuesto lleva UNA
    for i in (0, 1):
        assert "2,60" in sp.section_text(i)
    assert sp.secciones[2].material == sp.secciones[3].material
    assert sp.secciones[0].material.startswith("Silestone") and "Granito" in sp.secciones[1].material


def test_una_linea_con_medidas_nunca_va_a_las_comunes():
    sp = bs.alternativas_por_linea(BRIEF)
    assert all(re.search(r"\d\s*x\s*\d", sp.lineas[i]) is None for i in sp.comun)


def test_una_linea_con_medidas_de_un_ambiente_que_nadie_nombra_no_se_adivina():
    t = BRIEF.replace("medidas mesada de cocina de 2,60 x 0,60 e isla de 2,00 x 1,00", "lavadero de 1 x 0,5")
    assert bs.alternativas_por_linea(t) is None


def test_dos_banos_distintos_tienen_clave_distinta():
    t = ("cocina de 2 x 0,60 en silestone blanco norte o dekton kelya\n"
         "baño principal de 1,2 x 0,5 en mármol carrara\n"
         "baño de visitas de 1 x 0,5 en granito negro brasil")
    sp = bs.alternativas_por_linea(t)
    assert sp is not None
    assert [(s.ambiente_clave, s.ambiente_etiqueta) for s in sp.secciones] == [
        ("cocina", "Cocina"), ("cocina", "Cocina"), ("bano", "Baño"), ("bano-2", "Baño 2")]


def test_los_sinonimos_de_ambiente_salen_de_la_config():
    assert [c for c, _p in ambientes_en_linea("Cocina e isla en granito")] == ["cocina", "isla"]
    assert ambientes_en_linea("Vanitory en mármol") == [("bano", "Vanitory")]
    assert ambientes_en_linea("sin ambiente") == []


def test_config_nueva_con_la_llave_apagada():
    cfg = contexto_por_ambiente_config()
    assert cfg["vista_por_ambientes"] is False
    assert cfg["obra_por_defecto"] == "{cliente} - {localidad}"
    assert numeros_opciones()["dos"] == 2
    assert set(cfg["dudas"]) == {"pileta", "zocalo", "anafe", "borde"}
    assert cfg["dudas"]["borde"]["opciones"] == ["No lleva", "Frentín", "Regrueso", "Faldón"]
    assert cfg["borde_en"] == ["cocina", "isla"]


def test_obra_por_defecto():
    assert obra_por_defecto("Javi test", "Rosario") == "Javi test - Rosario"
    assert obra_por_defecto("Javi test", None) is None
    assert obra_por_defecto("", "Rosario") is None
    assert obra_por_defecto("Javi test", "  ") is None


def test_obra_explicita_manda_y_el_chip_no_cuenta():
    info = _extract(BRIEF)
    assert info.get("project") == "Cocina"  # lo que hoy hace el chip en la pantalla vieja
    obra, src = obra_del_pedido(BRIEF, info, {"client_name": "Javi test"}, {"data_known": [{"field": "Localidad", "value": "Rosario"}]})
    assert (obra, src) == ("Javi test - Rosario", "inferred")
    explicita = BRIEF + "\nObra: Casa Pérez"
    obra, src = obra_del_pedido(explicita, _extract(explicita), {"client_name": "Javi test"}, {})
    assert (obra, src) == ("Casa Pérez", None)
    assert obra_del_pedido(BRIEF, info, {"client_name": "Javi test"}, {}) == ("", "inferred")  # sin localidad: el Paso 2 la pide


def test_el_ambiente_sin_medidas_es_un_ambiente_del_quote():
    sp = bs.alternativas_por_linea(BRIEF)
    card = card_sin_medidas(sp.secciones[2])
    assert card["sectores"] == [{"id": "sector_1", "tipo": "bano", "etiqueta": "Baño", "tramos": [],
                                 "piezas_sin_medida": ["Vanitory"], "ambiguedades": [], "_manual": True}]
    assert card["source"] == "TEXT" and card["sin_medida"] == ["Vanitory"]
    amb = ambientes_del_quote({"dual_read_result": card})
    assert [(a["clave"], a["etiqueta"], a["piezas"]) for a in amb] == [("bano", "Baño", ["Vanitory"])]


def test_un_sector_sin_tramos_ni_piezas_sin_medida_sigue_sin_contar():
    assert ambientes_del_quote({"dual_read_result": {"sectores": [{"id": "s", "tipo": "cocina", "tramos": []}]}}) == []


async def test_los_cuatro_presupuestos_se_crean_con_ambiente_y_la_obra_del_pedido(db_session):
    sp = bs.alternativas_por_linea(BRIEF)
    db_session.add(Quote(id="base-amb", client_name="Javi test", project="", status="draft", messages=[]))
    await db_session.commit()
    created, failed = await create_material_siblings(
        db_session, sp, {"id": "base-amb", "client_name": "Javi test", "project": None, "localidad": None},
        original_text=BRIEF, parse_card=_parse, build_context=_ctx, extract_info=_extract, cfg={},
    )
    await db_session.commit()
    assert failed == [] and len(created) == 3
    rows = {r.id: r for r in (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "base-amb"))).scalars()}
    por_clave = sorted(((r.quote_breakdown["ambiente"]["clave"], r.quote_breakdown["ambiente"]["orden_material"]) for r in rows.values()))
    assert por_clave == [("bano", 0), ("bano", 1), ("cocina", 1)]
    for r in rows.values():
        assert r.project == "Javi test - Rosario" and r.project not in ("Vanitory", "Cocina", "Baño")
        assert r.quote_breakdown["project_source"] == "inferred"
        assert r.quote_breakdown["brief_original"] == BRIEF
        proyecto = [e for e in r.quote_breakdown["context_analysis_pending"]["data_known"] if e["field"] == "Proyecto"]
        assert proyecto == [{"field": "Proyecto", "value": "Javi test - Rosario", "source": "quote"}]
    banos = [r for r in rows.values() if r.quote_breakdown["ambiente"]["clave"] == "bano"]
    for r in banos:
        dr = r.quote_breakdown["dual_read_result"]
        assert dr["sectores"][0]["piezas_sin_medida"] == ["Vanitory"] and dr["sectores"][0]["tramos"] == []
        assert "2,60" not in r.messages[0]["content"][0]["text"]
        assert r.quote_breakdown["ambiente"]["elegir_material"] is True
        assert [a["clave"] for a in ambientes_del_quote(r.quote_breakdown)] == ["bano"]
    cocina = next(r for r in rows.values() if r.quote_breakdown["ambiente"]["clave"] == "cocina")
    assert cocina.quote_breakdown["ambiente"] == {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 1}


async def test_un_pedido_viejo_armado_por_la_ia_sigue_igual(db_session):
    """Sin ambiente en la sección (lo arma la IA, como siempre): la obra es el nombre de la sección y no hay `ambiente`."""
    from tests.test_brief_splitter import LINES, TEXT, _ok_data

    async def _parse_viejo(text, material, project):
        return {"sectores": [{"tramos": [{"largo_m": 1.6}]}], "material_principal": material}

    sp = build_split(LINES, _ok_data())
    assert all(not s.ambiente_clave for s in sp.secciones) and ambiente_bd(sp.secciones[0]) is None
    db_session.add(Quote(id="base-v", client_name="Estudio Prueba", project="Cocina", status="draft", messages=[]))
    await db_session.commit()
    await create_material_siblings(
        db_session, sp, {"id": "base-v", "client_name": "Estudio Prueba", "project": "Cocina", "localidad": "Funes"},
        original_text=TEXT, parse_card=_parse_viejo, build_context=_ctx,
        extract_info=lambda t: {"client_name": "Estudio Prueba", "material": None}, cfg={},
    )
    await db_session.commit()
    rows = (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "base-v"))).scalars().all()
    assert {r.project for r in rows} == {"Lavadero", "Baño suite"}
    assert all("ambiente" not in r.quote_breakdown and "project_source" not in r.quote_breakdown for r in rows)


async def test_seccion_sin_medidas_y_sin_ambiente_se_sigue_descartando(db_session):
    """Lo de siempre: sin ambiente conocido, una sección sin medidas no crea presupuesto (y se informa)."""
    from tests.test_brief_splitter import LINES, TEXT, _ok_data

    async def _nada(text, material, project):
        return None

    sp = build_split(LINES, _ok_data())
    db_session.add(Quote(id="base-n", client_name="X", project="Cocina", status="draft", messages=[]))
    await db_session.commit()
    created, failed = await create_material_siblings(
        db_session, sp, {"id": "base-n", "client_name": "X", "project": "Cocina"}, original_text=TEXT,
        parse_card=_nada, build_context=_ctx, extract_info=lambda t: {"client_name": "X"}, cfg={},
    )
    assert created == [] and len(failed) == 2
