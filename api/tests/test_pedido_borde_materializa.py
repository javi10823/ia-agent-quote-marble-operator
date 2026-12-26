"""Paso 2 por ambiente: el borde y el zócalo que el operador contesta SE VEN en el Despiece (y el cálculo los usa).

Caso real de Javi (15/12): cocina + isla en Silestone / granito y un vanitory en dos opciones de mármol. Contestó
borde «Regrueso» para la cocina y el Despiece del presupuesto A mostraba solo la mesada, el zócalo y la isla: la
respuesta quedaba como una bandera (`bd["regrueso"]`) y nadie creaba el regrueso. Además el aviso decía que había
«4 materiales» (dos de ellos eran el baño) y mandaba al menú «Variantes».

El modelo va con dobles de prueba: `parse_measurements` contesta «como producción» (SIEMPRE algo: si el texto no
trae «N x N» inventa un vanitory), y el contexto es un doble. `[CONTEXT_CONFIRMED]` con fuente TEXT es código puro."""
import json
import re

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent.agent import AgentService
from app.modules.agent.material_siblings import ambiente_bd, create_material_siblings
from app.modules.agent.router import _extract_calc_pieces_from_dual_read
from app.modules.quote_engine import brief_splitter as bs
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine import text_parser as tp
from app.modules.quote_engine.pedido import aplicar_borde, aviso_del_pedido
from app.modules.quote_engine.recalc_options import rebuild_input
from tests.pedido_fixtures import guardar, pedido_de_seis, tramo

BRIEF = """Cliente: Javi test · Ambiente: cocina · Plazo: 3 semanas

Presupuesto de mesada de cocina e isla en silestone blanco norte y algun granito blanco.
medidas mesada de cocina de 2,60 x 0,60 e isla en 2 x 1 metro.
vanitory en dos opciones de marmol barato.
con colocacion en rosario"""

BORDE_COCINA = {"pileta": "Integrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}
ISLA = {"pileta": "No lleva", "anafe": "Sí", "borde": "No lleva"}
BANO = {"pileta": "De apoyo", "zocalo": "Sí, 7 cm"}


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


def _como_produccion(monkeypatch):
    """El modelo del parser, como en producción: lee los «N x N» del texto y, si no hay ninguno, IGUAL contesta
    algo (un vanitory 0,60 × 0,50 inventado)."""
    async def _modelo(notes, material, project=""):
        pares = re.findall(r"(\d+(?:[.,]\d+)?)\s*x\s*(\d+(?:[.,]\d+)?)", notes)
        if not pares:
            return {"pieces": [{"description": "Vanitory", "largo": 0.6, "prof": 0.5}]}
        piezas = []
        for (a, b), nombre in zip(pares, ["Mesada cocina", "Isla"]):
            piezas.append({"description": nombre, "largo": float(a.replace(",", ".")), "prof": float(b.replace(",", "."))})
        return {"pieces": piezas}

    monkeypatch.setattr(tp, "parse_measurements", _modelo)


async def _ctx(text, quote, card, cfg):
    return {"data_known": [{"field": "Localidad", "value": "Rosario", "source": "brief"}]}


def _extract(text):
    from app.modules.agent.agent import _extract_quote_info
    return _extract_quote_info(text)


async def _armar_pedido(db_session, monkeypatch):
    """Lo que hace la creación con el brief real: A (raíz) con las piezas de la cocina y la isla, B su otra opción de
    material, C y D el baño sin medidas."""
    _como_produccion(monkeypatch)
    sp = bs.alternativas_por_linea(BRIEF)
    assert sp is not None and [s.ambiente_clave for s in sp.secciones] == ["cocina", "cocina", "bano", "bano"]
    card = await tp.parse_brief_to_card(sp.section_text(0), sp.secciones[0].material, "")
    assert [s["tipo"] for s in card["sectores"]] == ["cocina", "isla"]
    db_session.add(Quote(id="A", client_name="Javi test", project="Javi test - Rosario", material=sp.secciones[0].material,
                         localidad="Rosario", status=QuoteStatus.DRAFT, quote_kind="obra_material", messages=[],
                         quote_breakdown={"dual_read_result": card, "project_source": "inferred", "ambiente": ambiente_bd(sp.secciones[0])}))
    await db_session.commit()
    created, failed = await create_material_siblings(
        db_session, sp, {"id": "A", "client_name": "Javi test", "project": None, "localidad": "Rosario"}, original_text=BRIEF,
        parse_card=tp.parse_brief_to_card, build_context=_ctx, extract_info=_extract, cfg={})
    await db_session.commit()
    assert failed == [] and len(created) == 3
    return {c["id"]: c for c in created}


async def _confirmar_contexto(db_session, ids):
    agent = AgentService()
    for qid in ids:
        async for _ in agent.stream_chat(quote_id=qid, messages=[], user_message='[CONTEXT_CONFIRMED]{"answers":[]}',
                                         plan_bytes=None, plan_filename=None, db=db_session):
            pass
    db_session.expire_all()


async def _completar_bano(client, creados):
    r = await client.get("/api/quotes/A/pedido")
    assert r.status_code == 200, r.text
    ent = next(e for e in r.json()["ambientes"] if e["grupo"] == "bano")
    cocina = next(e for e in r.json()["ambientes"] if e["grupo"] == "cocina")
    b = next(p for p in cocina["presupuestos"] if p["letra"] == "B")
    r = await client.patch(f"/api/quotes/A/pedido/presupuestos/{b['id']}", json={"material": "granito blanco dallas"})
    assert r.status_code == 200, r.text
    mats = ["marmol carrara cd", "marmol carrara extra"]
    for p, m in zip(ent["presupuestos"], mats):
        r = await client.patch(f"/api/quotes/A/pedido/presupuestos/{p['id']}", json={"material": m})
        assert r.status_code == 200, r.text
    r = await client.post("/api/quotes/A/pedido/ambientes/bano/medidas", json={"descripcion": "Vanitory", "largo_mm": 1200, "ancho_mm": 550})
    assert r.status_code == 200, r.text


async def _confirmar(client, db_session, borde="Regrueso", zocalo="Sí, 5 cm"):
    ambientes = [{"clave": "cocina", "respuestas": {**BORDE_COCINA, "borde": borde, "zocalo": zocalo}},
                 {"clave": "isla", "respuestas": ISLA}, {"clave": "bano", "respuestas": BANO}]
    r = await client.post("/api/quotes/A/pedido/confirmar", json={"ambientes": ambientes})
    assert r.status_code == 200, r.text
    await _confirmar_contexto(db_session, [x["id"] for x in r.json()["presupuestos"]])


async def _bd(db_session, qid):
    db_session.expire_all()
    return (await db_session.get(Quote, qid)).quote_breakdown


def _piezas(bd):
    """(tipo, etiqueta, largo_m, alto/prof_m) como las ve el Despiece de la pantalla."""
    from app.modules.agent.router import _serialize_dual_read_to_pieces

    return [(p["type"], p["label"], round(p["width_mm"] / 1000, 2), round(p["depth_mm"] / 1000, 2))
            for p in _serialize_dual_read_to_pieces(bd["dual_read_result"])]


async def test_el_despiece_de_A_trae_lo_que_el_operador_eligio_en_el_paso_2(client, db_session, monkeypatch):
    creados = await _armar_pedido(db_session, monkeypatch)
    await _completar_bano(client, creados)
    await _confirmar(client, db_session)

    bd = await _bd(db_session, "A")
    piezas = _piezas(bd)
    assert ("encimera", "Mesada cocina", 2.6, 0.6) in piezas
    assert ("zocalo", "Zócalo trasero", 2.6, 0.05) in piezas
    assert ("regrueso", "Regrueso frente", 2.6, 0.05) in piezas       # ← lo que faltaba
    assert ("encimera", "Isla", 2.0, 1.0) in piezas
    assert not any(t == "regrueso" and l != 2.6 for t, _n, l, _a in piezas)   # la isla dijo «No lleva»

    # el cálculo usa esos metros: nada de «1 ml por defecto»
    calc = _extract_calc_pieces_from_dual_read(bd["dual_read_result"])
    data = rebuild_input(bd, calc)
    assert data["regrueso"] is True and data["regrueso_ml"] == 2.6
    from app.modules.quote_engine.calculator import calculate_quote

    res = calculate_quote({**data, "material": "SILESTONE BLANCO NORTE", "client_name": "Javi test", "project": "Javi test - Rosario",
                           "localidad": "Rosario", "plazo": "3 semanas"})
    assert res.get("ok") is not False, res
    assert not any("1 ml por defecto" in w for w in res.get("warnings") or []), res.get("warnings")
    assert res["regrueso_ml"] == 2.6

    # el aviso no cuenta ambientes como materiales ni manda a «Variantes»
    r = await client.get("/api/quotes/A/pieces")
    assert r.status_code == 200, r.text
    avisos = r.json()["warnings"]
    assert not any("materiales" in w or "Variantes" in w for w in avisos), avisos
    assert any(w.startswith("Cocina + Isla en Silestone Blanco Norte.") and "Otros ambientes del pedido: Baño (2 opciones)" in w
               for w in avisos), avisos


async def test_cambiar_el_borde_a_no_lleva_y_reconfirmar_quita_el_regrueso(client, db_session, monkeypatch):
    creados = await _armar_pedido(db_session, monkeypatch)
    await _completar_bano(client, creados)
    await _confirmar(client, db_session)
    assert any(t == "regrueso" for t, *_ in _piezas(await _bd(db_session, "A")))

    await _confirmar(client, db_session, borde="No lleva")
    bd = await _bd(db_session, "A")
    assert not any(t == "regrueso" for t, *_ in _piezas(bd))
    assert bd["regrueso"] is False and "regrueso_ml" not in bd
    assert "regrueso_ml" not in rebuild_input(bd, _extract_calc_pieces_from_dual_read(bd["dual_read_result"]))


async def test_cambiar_el_zocalo_no_deja_el_viejo(client, db_session, monkeypatch):
    creados = await _armar_pedido(db_session, monkeypatch)
    await _completar_bano(client, creados)
    await _confirmar(client, db_session)
    await _confirmar(client, db_session, zocalo="Sí, 7 cm")
    zocalos = [p for p in _piezas(await _bd(db_session, "A")) if p[0] == "zocalo"]
    assert zocalos == [("zocalo", "Zócalo trasero", 2.6, 0.07)]        # uno solo, con el alto nuevo
    await _confirmar(client, db_session, zocalo="No lleva")
    bd = await _bd(db_session, "A")
    assert [p for p in _piezas(bd) if p[0] == "zocalo"] == []
    # el m² del sector vuelve a ser solo el de la mesada
    assert bd["dual_read_result"]["sectores"][0]["m2_total"]["valor"] == 1.56


# ── unitarios de aplicar_borde ──

def _sector(tramos):
    return {"dual_read_result": {"sectores": [{"id": "s1", "tramos": tramos}]}}


AMB = [{"clave": "cocina", "sector_ids": ["s1"]}]


def test_regrueso_crea_la_pieza_con_el_largo_de_la_mesada_y_el_alto_de_la_config():
    bd = _sector([tramo("Mesada", 2.6, 0.6)])
    aplicar_borde(bd, AMB, {"cocina": {"borde": "Regrueso"}})
    (r,) = bd["dual_read_result"]["sectores"][0]["tramos"][0]["regrueso"]
    assert (r["ml"], r["alto_m"], r["origen"], r["lado"]) == (2.6, 0.05, "paso2:borde", "frente")
    assert bd["regrueso"] is True and bd["regrueso_ml"] == 2.6


def test_frentin_y_faldon_van_a_frentin_con_el_alto_de_faldon_de_la_config():
    for opcion in ("Frentín", "Faldón"):
        bd = _sector([tramo("Mesada", 2.0, 0.6)])
        aplicar_borde(bd, AMB, {"cocina": {"borde": opcion}})
        (f,) = bd["dual_read_result"]["sectores"][0]["tramos"][0]["frentin"]
        assert (f["ml"], f["alto_m"]) == (2.0, 0.05) and bd["frentin"] is True and bd["frentin_ml"] == 2.0


def test_cambiar_de_regrueso_a_frentin_no_deja_el_regrueso():
    bd = _sector([tramo("Mesada", 2.6, 0.6)])
    aplicar_borde(bd, AMB, {"cocina": {"borde": "Regrueso"}})
    aplicar_borde(bd, AMB, {"cocina": {"borde": "Frentín"}})
    t = bd["dual_read_result"]["sectores"][0]["tramos"][0]
    assert t["regrueso"] == [] and len(t["frentin"]) == 1
    assert bd["regrueso"] is False and "regrueso_ml" not in bd and bd["frentin"] is True


def test_lo_que_puso_el_operador_a_mano_no_se_pisa_al_reconfirmar():
    manual = {"lado": "frente", "ml": 1.0, "alto_m": 0.03, "_manual": True}
    t = tramo("Mesada", 2.6, 0.6)
    t["regrueso"] = [manual]
    bd = _sector([t])
    aplicar_borde(bd, AMB, {"cocina": {"borde": "No lleva"}})
    assert bd["dual_read_result"]["sectores"][0]["tramos"][0]["regrueso"] == [manual]


def test_sin_largo_no_se_inventa_ni_se_marca():
    t = tramo("Mesada", 2.6, 0.6)
    t["largo_m"] = {"valor": None}
    bd = _sector([t])
    aplicar_borde(bd, AMB, {"cocina": {"borde": "Regrueso"}})
    assert bd["dual_read_result"]["sectores"][0]["tramos"][0]["regrueso"] == []
    assert not bd.get("regrueso") and "regrueso_ml" not in bd


async def test_sin_medida_para_el_ml_el_pedido_no_se_confirma(client, db_session):
    qs = pedido_de_seis()
    await guardar(db_session, qs)
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": [
        {"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}}]})
    assert r.status_code == 422
    # (las demás faltas existen igual; acá interesa que NO se invente: ninguna pieza se escribió)
    db_session.expire_all()
    bd = (await db_session.get(Quote, "raiz")).quote_breakdown
    assert all(not t.get("regrueso") for s in bd["dual_read_result"]["sectores"] for t in s["tramos"])


def test_falta_medida_borde_bloquea_cuando_la_mesada_no_tiene_largo():
    from app.modules.quote_engine.pedido import armar_pedido, faltantes_del_pedido

    qs = pedido_de_seis()
    qs[0].quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["largo_m"] = {"valor": None}
    qs[0].quote_breakdown["servicios_por_ambiente"] = {"cocina": {"borde": "Regrueso"}}
    codes = {f["code"] for f in faltantes_del_pedido(armar_pedido(qs, "raiz")) if f["quote_id"] == "raiz"}
    assert "falta_medida_borde" in codes


def test_aviso_del_pedido_sin_hermanos_es_vacio_y_con_hermanos_nombra_ambientes_y_opciones():
    qs = pedido_de_seis()
    assert aviso_del_pedido(qs[0], [qs[0]]) == ""
    por_id = {q.id: q for q in qs}
    assert aviso_del_pedido(por_id["raiz"], qs) == (
        "Cocina + Isla en Silestone Blanco Norte 20MM. Otra opción de material: Granito Blanco Ceara. "
        "Otros ambientes del pedido: Baño (2 opciones), Baño 2, Lavadero, Quincho.")
    assert "materiales" not in aviso_del_pedido(por_id["raiz"], qs) and "Variantes" not in aviso_del_pedido(por_id["raiz"], qs)


def test_el_borde_de_la_isla_no_se_aplica_a_las_patas():
    pata = tramo("Pata de isla", 1.0, 0.9, "t2")
    pata["quantity"] = 2
    bd = _sector([tramo("Isla", 2.0, 1.0), pata])
    aplicar_borde(bd, AMB, {"cocina": {"borde": "Faldón"}})
    isla, pata = bd["dual_read_result"]["sectores"][0]["tramos"]
    assert len(isla["frentin"]) == 1 and pata["frentin"] == []
    assert bd["frentin"] is True and bd["frentin_ml"] == 2.0


def test_las_palabras_de_las_piezas_sin_borde_salen_de_la_config(monkeypatch):
    from app.core import company_config

    real = company_config.get
    monkeypatch.setattr(company_config, "get", lambda k, d=None: ["barra"] if k == "contexto.borde_excluye_piezas" else real(k, d))
    bd = _sector([tramo("Barra", 2.0, 0.4), tramo("Pata de isla", 1.0, 0.9, "t2")])
    aplicar_borde(bd, AMB, {"cocina": {"borde": "Regrueso"}})
    barra, pata = bd["dual_read_result"]["sectores"][0]["tramos"]
    assert barra["regrueso"] == [] and len(pata["regrueso"]) == 1
