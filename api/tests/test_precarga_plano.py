"""Lo escrito en el plano se carga solo. Frases y esperados escritos a mano."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.calc_preserva import claves_que_sobreviven
from app.modules.quote_engine.notas_servicios import ajustar_apoyo_con_respuestas
from app.modules.quote_engine.pedido import armar_pedido, validar_respuestas
from app.modules.quote_engine.precarga_plano import leer_texto, precargar

NOTAS = ["COCINA - Mesada en L - Granito Gris Mara", "Zocalo: 5 cm en el fondo y laterales contra pared. Pileta de apoyo."]


def _bd(notas, *tipos):
    tipos = tipos or ("cocina",)
    sectores = [{"id": f"s{i}", "tipo": t, "tramos": [{"id": f"t{i}", "descripcion": f"Mesada {t}", "largo_m": {"valor": 2.4}, "zocalos": []}]}
                for i, t in enumerate(tipos)]
    return {"ambiente": {"clave": tipos[0], "orden": 1, "orden_material": 0}, "dual_read_result": {"sectores": sectores, "notas_del_plano": notas}}


def _leido(texto):
    return {(s, v) for s, v, _, _ in leer_texto(texto) if v}


@pytest.mark.parametrize("texto, esperado", [
    ("Pileta de apoyo.", {("pileta", "De apoyo")}),
    ("Bacha Johnson doble", {("pileta", "Johnson")}),
    ("Sin zócalo", {("zocalo", "No lleva")}),
    ("Zócalo no lleva", {("zocalo", "No lleva")}),
    ("Zócalos no", {("zocalo", "No lleva")}),
    ("Anafe no lleva", {("anafe", "No")}),
    ("Cocina con zócalo de 7 cm, sin anafe", {("zocalo", "Sí, 7 cm"), ("anafe", "No")}),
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
    precargar(bd, cols, ["presupuesto para cocina"])
    assert bd["servicios_por_ambiente"]["cocina"] == {"pileta": "De apoyo", "zocalo": "Sí, 5 cm"}
    assert cols["pileta"] == "apoyo"
    assert {k: (v["de"], bool(v.get("aviso"))) for k, v in bd["servicios_origen"].items()} == {
        "cocina.pileta": ("plano", True), "cocina.zocalo": ("plano", True)}
    assert bd["dual_read_result"]["sectores"][0]["tramos"][0]["zocalos"][0]["alto_m"] == 0.05
    assert "servicios_origen" in claves_que_sobreviven()


def test_manda_el_pedido_y_no_se_pisa_lo_contestado():
    bd = _bd(NOTAS)
    precargar(bd, {}, ["la pileta es johnson"])
    assert bd["servicios_por_ambiente"]["cocina"]["pileta"] == "Johnson"
    bd = _bd(NOTAS)
    bd["servicios_por_ambiente"] = {"cocina": {"zocalo": "No lleva"}}
    precargar(bd, {}, [])
    assert bd["servicios_por_ambiente"]["cocina"]["zocalo"] == "No lleva"
    assert "cocina.zocalo" not in bd["servicios_origen"]


def test_un_plano_nuevo_reemplaza_lo_leido_del_anterior():
    bd = _bd(NOTAS)
    precargar(bd, {}, [])
    bd["dual_read_result"]["notas_del_plano"] = ["Sin zócalo"]
    precargar(bd, {}, [])
    assert bd["servicios_por_ambiente"]["cocina"] == {"zocalo": "No lleva"}


def test_con_dos_ambientes_solo_la_frase_que_lo_nombra():
    bd = _bd(["Cocina: pileta johnson", "Zócalo 5 cm"], "cocina", "baño")
    precargar(bd, {}, [])
    assert bd["servicios_por_ambiente"] == {"cocina": {"pileta": "Johnson"}}


@pytest.mark.asyncio
async def test_la_pantalla_recibe_el_origen_hasta_que_el_operador_cambia(db_session):
    bd = _bd(NOTAS)
    precargar(bd, {}, [])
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


@pytest.mark.parametrize("texto", [
    "Zócalos no se cotizan", "Zócalo por cuenta del cliente", "Zócalo cerámico 7 cm",
    "Zócalo 70 mm", "Zócalo h=7", "Zócalo h 60 cm", "Zocalo", "No hay anafe", "Anafe existente, no perforar",
    "No lleva zócalo lateral, solo trasero 5 cm", "sin perforación para pileta de apoyo",
    "Grifería Johnson", "Pileta (mueble bajo mesada en melamina)", "pileta de natación", "Sin pileta, la trae el cliente",
    "Sacar anafe", "Eliminar zócalo 5 cm", "Excluye pileta de apoyo", "Cambiar pileta de apoyo por empotrada",
    "Sin zócalo contra ventana", "sin zócalo izquierdo", "cotizar con y sin zócalo", "Regrueso 4 cm con zócalo",
    "Zócalo 2 cm de espesor", "Muebles de cocina con zócalo 10 cm", "Pileta empotrada o de apoyo", "Zócalo 7,5 cm",
    "No lleva pileta", "No incluye: grifería, pileta de apoyo, anafe, zócalo 5 cm", "Cocina sin zócalo, pileta, anafe",
    "Retirar: anafe, pileta de apoyo", "Provisto por terceros:\nanafe", "No incluye:\nzócalo 5 cm\npileta de apoyo",
])
def test_formas_raras_se_preguntan(texto):
    assert _leido(texto) == set()


def test_cada_ambiente_lo_suyo_y_el_operador_manda():
    bd = _bd(["Cocina con zócalo 5 cm, baño sin zócalo"], "cocina", "baño")
    precargar(bd, {}, [])
    assert bd["servicios_por_ambiente"] == {"cocina": {"zocalo": "Sí, 5 cm"}, "bano": {"zocalo": "No lleva"}}
    bd = _bd(["Pileta de apoyo"])
    precargar(bd, {}, ["la pileta es empotrada", "va el plano corregido"])
    assert bd["servicios_por_ambiente"]["cocina"]["pileta"] == "Empotrada"
    bd = _bd(["Pileta de apoyo"])
    precargar(bd, {}, ["empotrada, como siempre"])  # la nombra sin que se entienda: se pregunta
    assert not bd.get("servicios_por_ambiente")


def test_un_plano_nuevo_sin_notas_borra_lo_leido():
    bd, cols = _bd(NOTAS), {}
    precargar(bd, cols, [])
    bd["dual_read_result"] = _bd([])["dual_read_result"]
    precargar(bd, cols, [])
    assert not any(bd["servicios_por_ambiente"].values()) and "pileta" not in bd and "zocalo" not in bd
    assert cols["pileta"] is None and "servicios_origen" not in bd


@pytest.mark.parametrize("spa, entrada, esperado", [
    ({}, {"pileta": None}, (2, None)),                                                       # sin respuesta: como antes
    ({"bano": {"pileta": "De apoyo"}}, {"pileta": "apoyo", "pileta_qty": 1}, (None, 2)),      # dos baños: 2, no 1 ni 3
    ({"bano": {"pileta": "Empotrada"}}, {"pileta": "empotrada_cliente"}, (None, None)),       # contestó otra cosa
    ({"cocina": {"pileta": "Empotrada"}}, {"pileta": "empotrada_cliente", "pileta_apoyo_extra": 0}, (2, None)),
    ({"cocina": {"pileta": "Empotrada"}, "bano": {"pileta": "De apoyo"}},
     {"pileta": "empotrada_cliente", "pileta_apoyo_extra": 1}, (2, None)),
])
def test_agujeros_de_apoyo_con_respuestas(spa, entrada, esperado):
    ns, inputs = {"pileta_apoyo_extra": 2}, dict(entrada)
    ajustar_apoyo_con_respuestas(ns, inputs, spa)
    assert (ns.get("pileta_apoyo_extra"), inputs.get("pileta_qty")) == esperado


@pytest.mark.parametrize("despues", ["al final el zócalo no va", "sacá el zócalo"])
def test_si_lo_ultimo_del_operador_no_se_entiende_se_pregunta(despues):
    bd = _bd(NOTAS)
    precargar(bd, {}, ["cocina con zócalo 5 cm", despues])
    assert "zocalo" not in bd["servicios_por_ambiente"]["cocina"]


def test_repetir_lo_leido_que_no_es_opcion_vale():
    entrada = {"clave": "cocina", "dudas": [{"servicio": "pileta", "opciones": ["Empotrada"], "valor": "Johnson"}]}
    assert validar_respuestas(entrada, {"pileta": "Johnson"}) == {"pileta": "Johnson"}


@pytest.mark.parametrize("notas", [["Baño: pileta empotrada, zócalo 10 cm"], ["BAÑO", "Pileta de apoyo"]])
def test_lo_de_otro_ambiente_no_cae_en_el_unico_leido(notas):
    bd = _bd(notas)
    precargar(bd, {}, [])
    assert not bd.get("servicios_por_ambiente")
