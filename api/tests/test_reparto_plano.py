"""Plano de prueba del 24/12: 3 materiales → 3 presupuestos, cada uno con sus ambientes. No llama al modelo."""
import copy
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent import material_siblings as ms
from app.modules.quote_engine import plano_ambientes as pa
from app.modules.quote_engine import reparto_plano as rp
from app.modules.quote_engine.calc_preserva import preservar_claves_pedido
from app.modules.quote_engine.context_requirements import ambientes_del_quote
from app.modules.quote_engine.pedido import (
    PedidoError, aplicar_respuestas, armar_pedido, aviso_del_pedido, entrada_de, puede_borrarse,
)
from app.modules.quote_engine.multi_material_guard import enforce_text_card
from app.modules.quote_engine.pending_questions import detect_pending_questions
from app.modules.quote_engine.precarga_plano import precargar
from tests.test_plano_ambientes import _bd, _lectura, _zocalos, pagina  # noqa: F401 (fixture)

MARA, NORTE, PALOMA = "GRANITO GRIS MARA EXTRA 2 ESP", "SILESTONE BLANCO NORTE", "PURASTONE BLANCO PALOMA - 20MM"


async def _contexto(brief, quote, dual, cfg=None, analysis=None):
    return {"data_known": [{"field": "Material", "value": quote["material"]}], "_brief_analysis_raw": analysis}


async def _crear(db, pagina, pedidos=(), quote=None):
    bd, cols = _bd(pagina, pedidos)
    bd["ambiente"] = {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 0}
    if quote is None:
        quote = Quote(id=str(uuid.uuid4()), client_name="Laura", project="", messages=[], status=QuoteStatus.DRAFT)
        db.add(quote)
        await db.commit()
    rbd, rcols, _ctx, n = await ms.crear_hermanos_de_plano(
        db, quote, bd, cols, {"_brief_analysis_raw": {}}, list(pedidos),
        build_context=_contexto, detect_questions=lambda c, m: [], cfg={},
    )
    quote.quote_breakdown = rbd
    for k, v in rcols.items():
        setattr(quote, k, v)
    await db.commit()
    familia = (await db.execute(select(Quote).where((Quote.id == quote.id) | (Quote.parent_quote_id == quote.id)))).scalars().all()
    return quote, familia, n


def _claves(q):
    return [a["clave"] for a in ambientes_del_quote(q.quote_breakdown)]


@pytest.mark.asyncio
async def test_tres_presupuestos_con_sus_ambientes(db_session, pagina):  # noqa: F811
    raiz, familia, n = await _crear(db_session, pagina)
    assert n == 3 and len(familia) == 3
    q = {x.material: x for x in familia}
    assert {m: _claves(x) for m, x in q.items()} == {
        MARA: ["cocina", "bano"], NORTE: ["cocina", "isla"], PALOMA: ["isla", "bano"]}
    assert raiz.material == MARA
    assert q[PALOMA].anafe is False and q[NORTE].anafe is True
    assert q[PALOMA].quote_breakdown["servicios_por_ambiente"].keys() == {"isla", "bano"}
    assert q[NORTE].quote_breakdown["dual_read_result"]["flete_en_principal"] is False


@pytest.mark.asyncio
async def test_paso2_un_paso_por_ambiente(db_session, pagina):  # noqa: F811
    _raiz, familia, _n = await _crear(db_session, pagina)
    pedido = armar_pedido(familia, "r")
    assert [(e["sub_ambiente"], [p["material"] for p in e["presupuestos"]]) for e in pedido["ambientes"]] == [
        ("cocina", [MARA, NORTE]), ("isla", [NORTE, PALOMA]), ("bano", [MARA, PALOMA])]
    assert [p["largo_m"] for p in pedido["ambientes"][1]["piezas"]] == [1.8]
    assert all(e["sin_agregar_material"] for e in pedido["ambientes"])
    cambios = aplicar_respuestas(familia, entrada_de(pedido, "isla"), {"borde": "No lleva"})
    assert {q.material for q in familia if q.id in cambios} == {NORTE, PALOMA}
    norte = next(q for q in familia if q.material == NORTE)
    assert aviso_del_pedido(norte, familia).startswith("Cocina + Isla en Silestone Blanco Norte. Otros presupuestos")
    mara = next(q for q in familia if q.material == MARA)
    puede_borrarse(familia, mara.id)
    with pytest.raises(PedidoError):
        puede_borrarse([q for q in familia if q.material != PALOMA], mara.id)


@pytest.mark.asyncio
async def test_releer_no_duplica_y_no_pisa_lo_confirmado(db_session, pagina):  # noqa: F811
    raiz, familia, _n = await _crear(db_session, pagina)
    ids = {q.id for q in familia}
    raiz, familia, n = await _crear(db_session, pagina, quote=raiz)
    assert n == 3 and {q.id for q in familia} == ids
    assert not await ms.reparto_tocado(db_session, raiz)
    hijo = next(q for q in familia if q.id != raiz.id)
    hijo.quote_breakdown = {**hijo.quote_breakdown, "verified_context_analysis": {"ok": 1}}
    await db_session.commit()
    assert await ms.reparto_tocado(db_session, raiz)


@pytest.mark.asyncio
async def test_si_el_operador_nombra_material_no_se_reparte(db_session, pagina):  # noqa: F811
    _raiz, familia, n = await _crear(db_session, pagina, pedidos=("cotizar todo en Silestone Blanco Norte",))
    assert n == 1 and len(familia) == 1 and not familia[0].quote_breakdown.get("reparto_plano")


@pytest.mark.parametrize("pedidos,decide", [
    ((), False), (("(adjuntó plano: cocina.pdf)",), False), (("cocina, isla y baño",), False),
    (("solo la cocina",), True), (("presupuestar el baño",), True), (("todo sin la isla",), True),
])
def test_operador_decide(pedidos, decide):
    assert rp.operador_decide(list(pedidos), ["cocina", "isla", "bano"]) is decide


@pytest.mark.parametrize("renglones", [
    ["Material opcion A: Granito Gris Mara o similar"], ["Material: a definir"], ["Material opcion A: Onix Fantasia"],
])
def test_material_dudoso(renglones):
    assert rp.materiales_de_zona(renglones) == ([], True)


def test_un_ambiente_sin_material_no_reparte_y_avisa():
    sector = lambda t: {"id": t, "tipo": t, "tramos": [{"descripcion": t}]}  # noqa: E731
    dual = {"sectores": [sector("cocina"), sector("bano")],
            "textos_por_ambiente": {"cocina": ["Material opcion A: Granito Gris Mara",
                                               "Material opcion B: Silestone Blanco Norte"], "bano": []}}
    assert rp.repartir(dual, []) == ([], True)


@pytest.mark.asyncio
async def test_el_camino_del_plano_crea_los_tres(db_session, pagina, monkeypatch):  # noqa: F811
    from app.modules.agent import agent as agent_mod
    from app.modules.quote_engine import context_analyzer, dual_reader
    from app.modules.quote_engine.pedido import faltantes_del_pedido
    from tests.test_plano_ambientes import _lectura

    async def _leer(*a, **k):
        return _lectura()

    async def _ctx(brief, quote, dual, cfg=None, analysis=None):
        return {"assumptions": [], "pending_questions": [], "_brief_analysis_raw": analysis or {}}

    monkeypatch.setattr(dual_reader, "dual_read_crop", _leer)
    monkeypatch.setattr(context_analyzer, "build_context_analysis", _ctx)
    db_session.add(Quote(id="q-multi", client_name="PRUEBA QA", project="", status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()
    ok, chunks = await agent_mod._run_dual_read(db_session, "q-multi", b"plano", plan_hash="h", plan_pagina=pagina,
                                               user_message="Cliente: PRUEBA QA · Plazo: 45 días\n\nProcesá este brief y armá presupuesto.")
    assert ok and any("3 materiales" in str(c.get("content")) for c in chunks)
    familia = (await db_session.execute(select(Quote))).scalars().all()
    for q in familia:
        await db_session.refresh(q)
    assert sorted(q.material for q in familia) == sorted([MARA, NORTE, PALOMA])
    assert {q.project for q in familia} == {"Casa Benitez - Funes"}
    assert {q.quote_breakdown.get("plazo") for q in familia} == {"45 días"}
    ped = armar_pedido(familia, "q-multi")
    assert [e["etiqueta"] for e in ped["ambientes"]] == ["Cocina", "Isla", "Baño"]
    assert {p["nota"] for e in ped["ambientes"] for p in e["presupuestos"]} == {"Leído del plano"}
    # solo falta el borde (siempre se pregunta) y lo que el plano no dice
    assert {f["code"] for f in faltantes_del_pedido(ped)} <= {"falta_borde", "falta_zocalo", "falta_localidad"}


# ── revisión y prueba en pantalla ──

def _sector(t, desc=None):
    return {"id": t, "tipo": t, "tramos": [{"descripcion": desc or t}]}


@pytest.mark.asyncio
async def test_las_notas_de_otro_ambiente_no_viajan(db_session, pagina):  # noqa: F811
    _raiz, familia, _n = await _crear(db_session, pagina)
    dual = copy.deepcopy(familia[0].quote_breakdown["dual_read_result"])
    dual["textos_por_ambiente"] = {"cocina": ["Cocina con todo"], "isla": [], "bano": ["Vanitory: faldon con buña"]}
    dual["textos_generales"] = ["Obra: Casa Benitez"]
    dual["notas_texto_plano"] = ["Cocina con todo Vanitory: faldon con buña", "Bacha de apoyo en baño", "Todo con frentin recto"]
    norte = rp.recortar_lectura(dual, ["cocina", "isla"])["notas_texto_plano"]
    assert norte == ["Cocina con todo", "Todo con frentin recto"]
    mara = rp.recortar_lectura(dual, ["cocina", "bano"])["notas_texto_plano"]
    assert "Vanitory: faldon con buña" in mara and "Bacha de apoyo en baño" in mara


@pytest.mark.asyncio
async def test_no_se_relee_desde_un_hijo_ni_con_material_cambiado_ni_quitado(db_session, pagina):  # noqa: F811
    raiz, familia, _n = await _crear(db_session, pagina)
    hijo = next(q for q in familia if q.id != raiz.id)
    assert await ms.reparto_tocado(db_session, hijo) == ms.REPARTO_EN_HIJO
    original = hijo.material
    hijo.material = "GRANITO NEGRO BRASIL EXTRA 2 ESP"
    await db_session.commit()
    assert await ms.reparto_tocado(db_session, raiz)
    hijo.material = original
    await db_session.commit()
    assert not await ms.reparto_tocado(db_session, raiz)
    await db_session.delete(hijo)
    await db_session.commit()
    assert await ms.reparto_tocado(db_session, raiz)


def test_dos_acabados_del_mismo_color_son_dos_presupuestos():
    ops = ["Material opcion A: Silestone Blanco Zeus", "Material opcion B: Silestone Blanco Zeus Suede"]
    dual = {"sectores": [_sector("cocina"), _sector("bano")], "textos_por_ambiente": {"cocina": ops, "bano": ops}}
    grupos, aviso = rp.repartir(dual, [])
    assert [g[0] for g in grupos] == ["SILESTONE BLANCO ZEUS", "SILESTONE BLANCO ZEUS SUEDE"] and not aviso


def test_un_solo_material_en_el_plano_no_avisa():
    dual = {"sectores": [_sector("cocina"), _sector("isla")],
            "textos_por_ambiente": {"cocina": ["Material: Granito Gris Mara"]}}
    assert rp.repartir(dual, []) == ([], False)


@pytest.mark.asyncio
async def test_la_raiz_y_las_alternativas_cobran_su_flete(db_session, pagina):  # noqa: F811
    _raiz, familia, _n = await _crear(db_session, pagina)
    assert [q.quote_breakdown["dual_read_result"]["flete_en_principal"] for q in familia] == [False] * 3


def test_reparto_sobrevive_al_calculo():
    viejo = {"reparto_plano": {"material": "A"}}
    assert preservar_claves_pedido({}, viejo)["reparto_plano"] == viejo["reparto_plano"]


def test_el_calculo_usa_las_piezas_del_presupuesto_y_no_el_material_de_otro():
    bd = {"reparto_plano": {"materiales": ["GRIS MARA", "BLANCO NORTE"]}}
    inputs = {"material": "BLANCO NORTE", "pieces": [{"largo": 9}]}
    enforce_text_card(inputs, {"source": "SCANNED_PIECES"}, "GRIS MARA", lambda d: [{"largo": 1}], bd=bd)
    assert inputs == {"material": "GRIS MARA", "pieces": [{"largo": 1}]}
    inputs = {"material": "GRIS MARA", "pieces": [{"largo": 1}]}  # el borde del Paso 2 también manda
    enforce_text_card(inputs, {"source": "SCANNED_PIECES", "sectores": [{"borde": "Frentín"}]}, "GRIS MARA",
                      lambda d: [{"largo": 1}], bd={**bd, "frentin": True, "frentin_ml": 2.0})
    assert inputs["frentin"] and inputs["frentin_ml"] == 2.0
    inputs = {"material": "NEGRO BRASIL", "pieces": [{"largo": 1}]}  # el operador pidió otro: manda lo suyo
    enforce_text_card(inputs, {"source": "SCANNED_PIECES"}, "GRIS MARA", lambda d: [{"largo": 1}], bd=bd)
    assert inputs["material"] == "NEGRO BRASIL"


@pytest.mark.asyncio
async def test_el_aviso_nombra_a_todos_aunque_ya_esten_calculados(db_session, pagina):  # noqa: F811
    _raiz, familia, _n = await _crear(db_session, pagina)
    for q in familia:  # lo que queda guardado después de calcular
        q.quote_breakdown = preservar_claves_pedido(
            {"dual_read_result": q.quote_breakdown["dual_read_result"]}, q.quote_breakdown)
    for q in familia:
        aviso = aviso_del_pedido(q, familia).lower()
        assert all(m.lower() in aviso for m in (MARA, NORTE, PALOMA))


def test_isla_leida_del_plano_no_pregunta_ni_recomienda():
    isla = {"id": "i", "tipo": "isla", "tramos": [{"descripcion": "Isla", "largo_m": {"valor": 1.8},
                                                   "ancho_m": {"valor": 0.9, "status": "CONFIRMADO"}}]}
    ids = lambda d: {q["id"] for q in detect_pending_questions("", d)}  # noqa: E731
    assert "isla_profundidad" not in ids({"sectores": [isla], "textos_por_ambiente": {"isla": []}})
    assert "isla_profundidad" in ids({"sectores": [isla]})
    sin_isla = {"sectores": [_sector("cocina"), _sector("bano")], "textos_por_ambiente": {"cocina": [], "bano": []}}
    assert not {i for i in ids(sin_isla) if i.startswith("isla")}


@pytest.mark.asyncio
async def test_no_lleva_sigue_valiendo_al_releer(db_session, pagina):  # noqa: F811
    dual = _lectura()
    pa.separar_sectores(dual, pagina)
    bd, cols = {"dual_read_result": dual, "servicios_por_ambiente": {"bano": {"zocalo": "No lleva"}}}, {}
    precargar(bd, cols, [])
    assert not _zocalos(bd, "bano")
    bd["servicios_por_ambiente"]["bano"]["zocalo"] = "10 cm"  # otra altura, y los lados que faltaban
    precargar(bd, cols, [])
    assert [z["alto_m"] for z in _zocalos(bd, "bano")] == [0.1] * 3



def test_nota_que_nombra_un_ambiente_manda_sobre_el_recuadro():
    from app.modules.quote_engine.reparto_plano import notas_de_ambientes

    apoyo, buna, todos = "Pileta de apoyo en baño", "Baño: faldon con buña", "Todos los faldones con buña"
    dual = {"textos_por_ambiente": {"isla": [apoyo], "cocina": [buna, todos], "bano": []},
            "notas_texto_plano": [apoyo, buna, todos]}
    assert notas_de_ambientes(dual, ["cocina", "isla"]) == [todos]
    assert notas_de_ambientes(dual, ["isla", "bano"]) == [apoyo, buna, todos]


def test_avisa_si_el_texto_del_operador_frena_el_reparto():
    from app.modules.quote_engine.reparto_plano import repartir

    dual = {"sectores": [{"id": c, "tipo": c, "tramos": [{"descripcion": c}]} for c in ("cocina", "bano")],
            "textos_por_ambiente": {"cocina": ["Material: Granito Gris Mara"],
                                    "bano": ["Material: Silestone Blanco Norte"]}}
    assert repartir(dual, ["En el baño la bacha es de apoyo"]) == ([], True)
    assert repartir(dual, ["todo en granito gris mara"]) == ([], False)
