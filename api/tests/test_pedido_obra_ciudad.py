"""Paso 2 por ambiente: la obra del pedido es «{cliente} - {localidad}», nunca «cliente - material».

Caso real de Javi (15/12): el brief no dice la ciudad en un lugar que el análisis encuentre y el presupuesto A (el
primero, que tiene su propio camino de creación) quedaba con la obra «Javi test - Silestone Blanco Norte»; se copiaba a
los otros tres y, al cargar «Rosario», solo cambiaba el del baño. El modelo va con dobles: el parser y el contexto no
llaman a nada de afuera."""
import re

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.agent.material_siblings import ambiente_bd, aplicar_obra_del_pedido, create_material_siblings
from app.modules.quote_engine import brief_splitter as bs
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine import text_parser as tp

BRIEF = """Cliente: Javi test · Ambiente: cocina · Plazo: 3 semanas

Presupuesto de mesada de cocina e isla en silestone blanco norte y algun granito blanco.
medidas mesada de cocina de 2,60 x 0,60 e isla en 2 x 1 metro.
vanitory en dos opciones de marmol barato.
con colocacion en rosario"""


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))

    async def _modelo(notes, material, project=""):
        pares = re.findall(r"(\d+(?:[.,]\d+)?)\s*x\s*(\d+(?:[.,]\d+)?)", notes)
        if not pares:
            return {"pieces": [{"description": "Vanitory", "largo": 0.6, "prof": 0.5}]}
        return {"pieces": [{"description": n, "largo": float(a.replace(",", ".")), "prof": float(b.replace(",", "."))}
                           for (a, b), n in zip(pares, ["Mesada cocina", "Isla"])]}

    monkeypatch.setattr(tp, "parse_measurements", _modelo)


def _extract(text):
    from app.modules.agent.agent import _extract_quote_info
    return _extract_quote_info(text)


async def _sin_localidad(text, quote, card, cfg):
    return {"data_known": []}   # el análisis no encontró la ciudad


async def _crear(db_session, brief=BRIEF, material_viejo="Javi test - Silestone Blanco Norte"):
    """La raíz como la arma `agent.py` (con `aplicar_obra_del_pedido`) y sus tres hermanos."""
    sp = bs.alternativas_por_linea(brief)
    assert sp is not None
    card = await tp.parse_brief_to_card(sp.section_text(0), sp.secciones[0].material, "")
    ctx = await _sin_localidad("", {}, card, {})
    upd: dict = {"project": material_viejo}     # lo que había antes de este paso (el chip o el material)
    bd = {"dual_read_result": card, "ambiente": ambiente_bd(sp.secciones[0])}
    aplicar_obra_del_pedido(upd, bd, brief, _extract(brief), {"client_name": "Javi test", "localidad": None}, ctx)
    db_session.add(Quote(id="A", client_name="Javi test", project=upd["project"], material=sp.secciones[0].material,
                         status=QuoteStatus.DRAFT, quote_kind="obra_material", messages=[], quote_breakdown=bd))
    await db_session.commit()
    await create_material_siblings(db_session, sp, {"id": "A", "client_name": "Javi test", "project": None, "localidad": None},
                                   original_text=brief, parse_card=tp.parse_brief_to_card, build_context=_sin_localidad,
                                   extract_info=_extract, cfg={})
    await db_session.commit()


async def _todos(db_session):
    from sqlalchemy import select
    db_session.expire_all()
    return list((await db_session.execute(select(Quote))).scalars())


async def test_sin_localidad_los_cuatro_quedan_sin_obra_e_inferida(client, db_session):
    await _crear(db_session)
    qs = await _todos(db_session)
    assert len(qs) == 4
    assert {q.project for q in qs} == {""} and {q.quote_breakdown["project_source"] for q in qs} == {"inferred"}
    r = await client.get("/api/quotes/A/pedido")
    assert r.status_code == 200, r.text
    assert r.json()["datos"]["obra"] == {"valor": "", "origen": "cliente_localidad"}


async def test_al_cargar_la_localidad_los_cuatro_quedan_con_la_ciudad_y_ninguno_con_el_material(client, db_session):
    await _crear(db_session)
    r = await client.patch("/api/quotes/A/pedido", json={"datos": {"localidad": "Rosario"}})
    assert r.status_code == 200, r.text
    qs = await _todos(db_session)
    assert {q.project for q in qs} == {"Javi test - Rosario"}
    assert not any("silestone" in (q.project or "").lower() for q in qs)
    assert r.json()["datos"]["obra"] == {"valor": "Javi test - Rosario", "origen": "cliente_localidad"}


async def test_una_obra_inferida_vieja_con_el_material_se_arregla_al_cargar_la_localidad(client, db_session):
    """Los pedidos que ya se crearon con «Javi test - Silestone Blanco Norte» (inferida) no quedan trabados."""
    await _crear(db_session)
    for q in await _todos(db_session):
        q.project = "Javi test - Silestone Blanco Norte"
    await db_session.commit()
    r = await client.patch("/api/quotes/A/pedido", json={"datos": {"localidad": "Rosario"}})
    assert r.status_code == 200, r.text
    assert {q.project for q in await _todos(db_session)} == {"Javi test - Rosario"}


async def test_una_obra_escrita_por_el_operador_no_se_pisa_con_la_localidad(client, db_session):
    await _crear(db_session)
    r = await client.patch("/api/quotes/A/pedido", json={"datos": {"obra": {"valor": "Casa Pérez", "origen": "editado"}}})
    assert r.status_code == 200, r.text
    r = await client.patch("/api/quotes/A/pedido", json={"datos": {"localidad": "Rosario"}})
    assert {q.project for q in await _todos(db_session)} == {"Casa Pérez"}
    assert r.json()["datos"]["obra"]["origen"] == "editado"


async def test_con_obra_explicita_en_el_brief_el_origen_es_brief(client, db_session):
    await _crear(db_session, brief=BRIEF + "\nObra: Casa Pérez")
    qs = await _todos(db_session)
    assert {q.project for q in qs} == {"Casa Pérez"} and all("project_source" not in q.quote_breakdown for q in qs)
    r = await client.get("/api/quotes/A/pedido")
    assert r.json()["datos"]["obra"] == {"valor": "Casa Pérez", "origen": "brief"}


def test_la_raiz_no_usa_cliente_material():
    upd, bd = {"project": "Javi test - Silestone Blanco Norte"}, {}
    aplicar_obra_del_pedido(upd, bd, BRIEF, _extract(BRIEF), {"client_name": "Javi test", "localidad": None}, {"data_known": []})
    assert upd["project"] == "" and bd["project_source"] == "inferred"
    aplicar_obra_del_pedido(upd, bd, BRIEF, _extract(BRIEF), {"client_name": "Javi test", "localidad": "Rosario"}, {"data_known": []})
    assert upd["project"] == "Javi test - Rosario" and bd["project_source"] == "inferred"
