"""Plano de prueba del 24/12: 3 materiales → 3 presupuestos, cada uno con sus ambientes. No llama al modelo."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent import material_siblings as ms
from app.modules.quote_engine import reparto_plano as rp
from app.modules.quote_engine.context_requirements import ambientes_del_quote
from app.modules.quote_engine.pedido import (
    PedidoError, aplicar_respuestas, armar_pedido, aviso_del_pedido, entrada_de, puede_borrarse,
)
from tests.test_plano_ambientes import _bd, pagina  # noqa: F401 (fixture)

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
            "textos_por_ambiente": {"cocina": ["Material: Granito Gris Mara"], "bano": []}}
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
    ok, chunks = await agent_mod._run_dual_read(db_session, "q-multi", b"plano", user_message="", plan_hash="h",
                                               plan_pagina=pagina)
    assert ok and any("3 materiales" in str(c.get("content")) for c in chunks)
    familia = (await db_session.execute(select(Quote))).scalars().all()
    for q in familia:
        await db_session.refresh(q)
    assert sorted(q.material for q in familia) == sorted([MARA, NORTE, PALOMA])
    assert {q.project for q in familia} == {"Casa Benitez - Funes"}
    ped = armar_pedido(familia, "q-multi")
    assert [e["etiqueta"] for e in ped["ambientes"]] == ["Cocina", "Isla", "Baño"]
    assert {p["nota"] for e in ped["ambientes"] for p in e["presupuestos"]} == {"Leído del plano"}
    # solo falta el borde (siempre se pregunta) y lo que el plano no dice
    assert {f["code"] for f in faltantes_del_pedido(ped)} <= {"falta_borde", "falta_zocalo", "falta_localidad"}
