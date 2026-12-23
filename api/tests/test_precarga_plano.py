"""Lo escrito en el plano se carga solo. Frases y esperados escritos a mano."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.calc_preserva import claves_que_sobreviven
from app.modules.quote_engine.pedido import armar_pedido
from app.modules.quote_engine.precarga_plano import leer_texto, precargar

NOTAS = ["COCINA - Mesada en L - Granito Gris Mara", "Zocalo: 5 cm en el fondo y laterales contra pared. Pileta de apoyo."]


def _bd(notas, *tipos):
    tipos = tipos or ("cocina",)
    sectores = [{"id": f"s{i}", "tipo": t, "tramos": [{"id": f"t{i}", "descripcion": f"Mesada {t}", "largo_m": {"valor": 2.4}, "zocalos": []}]}
                for i, t in enumerate(tipos)]
    return {"ambiente": {"clave": tipos[0], "orden": 1, "orden_material": 0}, "dual_read_result": {"sectores": sectores, "notas_del_plano": notas}}


def _leido(texto):
    return {(s, v) for s, v, _ in leer_texto(texto)}


@pytest.mark.parametrize("texto, esperado", [
    ("Pileta de apoyo.", {("pileta", "De apoyo")}),
    ("Bacha Johnson doble", {("pileta", "Johnson")}),
    ("No lleva pileta", {("pileta", "No lleva")}),
    ("Sin zócalo", {("zocalo", "No lleva")}),
    ("Zócalo de granito 0,10", {("zocalo", "Sí, 10 cm")}),
    ("Lleva zócalo", {("zocalo", "Sí, 5 cm")}),
    ("Anafe a gas", {("anafe", "Sí")}),
    ("sin anafe", {("anafe", "No")}),
])
def test_lo_que_esta_escrito(texto, esperado):
    assert _leido(texto) == esperado


@pytest.mark.parametrize("texto", [
    "Pileta a definir", "Zócalo? consultar", "Mesada 2,40 x 0,60", "Pileta apoyo o empotrada a confirmar",
    "Zócalo 5 cm atrás y 10 cm al costado", "Pileta",
])
def test_ante_la_duda_no_carga_nada(texto):
    assert _leido(texto) == set()


def test_carga_marca_el_origen_avisa_y_no_pregunta_el_borde():
    bd, cols = _bd(NOTAS), {}
    precargar(bd, cols, "presupuesto para cocina")
    assert bd["servicios_por_ambiente"]["cocina"] == {"pileta": "De apoyo", "zocalo": "Sí, 5 cm"}
    assert cols["pileta"] == "apoyo"
    assert {k: (v["de"], bool(v.get("aviso"))) for k, v in bd["servicios_origen"].items()} == {
        "cocina.pileta": ("plano", True), "cocina.zocalo": ("plano", True)}
    assert bd["dual_read_result"]["sectores"][0]["tramos"][0]["zocalos"][0]["alto_m"] == 0.05
    assert "servicios_origen" in claves_que_sobreviven()


def test_manda_el_pedido_y_no_se_pisa_lo_contestado():
    bd = _bd(NOTAS)
    precargar(bd, {}, "la pileta es johnson")
    assert bd["servicios_por_ambiente"]["cocina"]["pileta"] == "Johnson"
    bd = _bd(NOTAS)
    bd["servicios_por_ambiente"] = {"cocina": {"zocalo": "No lleva"}}
    precargar(bd, {}, "")
    assert bd["servicios_por_ambiente"]["cocina"]["zocalo"] == "No lleva"
    assert "cocina.zocalo" not in bd["servicios_origen"]


def test_un_plano_nuevo_reemplaza_lo_leido_del_anterior():
    bd = _bd(NOTAS)
    precargar(bd, {}, "")
    bd["dual_read_result"]["notas_del_plano"] = ["Sin zócalo"]
    precargar(bd, {}, "")
    assert bd["servicios_por_ambiente"]["cocina"] == {"zocalo": "No lleva"}


def test_con_dos_ambientes_solo_la_frase_que_lo_nombra():
    bd = _bd(["Cocina: pileta johnson", "Zócalo 5 cm"], "cocina", "baño")
    precargar(bd, {}, "")
    assert bd["servicios_por_ambiente"] == {"cocina": {"pileta": "Johnson"}}


@pytest.mark.asyncio
async def test_la_pantalla_recibe_el_origen_hasta_que_el_operador_cambia(db_session):
    bd = _bd(NOTAS)
    precargar(bd, {}, "")
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito", status=QuoteStatus.DRAFT, quote_breakdown=bd))
    await db_session.commit()
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()

    def _dudas():
        return {d["servicio"]: d for d in armar_pedido([q], qid)["ambientes"][0]["dudas"]}

    assert (_dudas()["zocalo"]["valor"], _dudas()["zocalo"]["origen"]) == ("Sí, 5 cm", "plano")
    assert _dudas()["borde"]["valor"] is None and "origen" not in _dudas()["borde"]
    q.quote_breakdown = {**bd, "servicios_por_ambiente": {"cocina": {"pileta": "De apoyo", "zocalo": "No lleva"}}}
    assert "origen" not in _dudas()["zocalo"]


@pytest.mark.asyncio
async def test_el_camino_del_plano_guarda_lo_escrito(db_session, monkeypatch):
    from app.modules.agent import agent as agent_mod
    from app.modules.quote_engine import context_analyzer, dual_reader

    async def _lectura(*a, **k):
        return {"sectores": _bd([])["dual_read_result"]["sectores"]}

    async def _contexto(*a, **k):
        return {"assumptions": [], "pending_questions": []}

    monkeypatch.setattr(dual_reader, "dual_read_crop", _lectura)
    monkeypatch.setattr(context_analyzer, "build_context_analysis", _contexto)
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()

    ok, _ = await agent_mod._run_dual_read(db_session, qid, b"plano", user_message="cocina", plan_hash="h",
                                          extracted_cota_values=[2.4], plan_notas=NOTAS)
    assert ok
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.quote_breakdown["servicios_por_ambiente"]["cocina"] == {"pileta": "De apoyo", "zocalo": "Sí, 5 cm"}
    assert q.pileta == "apoyo"
