"""Paso 2 por ambiente · PR 4: POST /pedido/confirmar y el borde. El caso de Javi, de punta a punta y sin modelo."""
import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.pedido import aplicar_borde
from tests.pedido_fixtures import guardar, pedido_de_seis, sector, tramo

TODOS = ("raiz", "c2", "b1", "b2", "bb", "lv", "qn")


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


def _seis():
    qs = pedido_de_seis()
    for q in qs[:2]:  # la «isla» es una barra: sin zócalo propio y sin la palabra «isla» que ya lo excluye por nombre
        q.quote_breakdown["dual_read_result"]["sectores"][1]["tramos"][0]["descripcion"] = "Barra desayunador"
    return qs


RESPUESTAS = [
    {"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Frentín"}},
    {"clave": "isla", "respuestas": {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}},
    {"clave": "bano", "respuestas": {"pileta": "De apoyo", "zocalo": "Sí, 7 cm"}},
    {"clave": "bano-2", "respuestas": {"pileta": "Integrada", "zocalo": "No lleva"}},
    {"clave": "lavadero", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva"}},
    {"clave": "quincho", "respuestas": {"pileta": "No lleva", "zocalo": "Sí, 5 cm", "anafe": "No"}},
]


async def _completar(client):
    """Lo que hace el operador: elige los dos mármoles y carga la medida del vanitory."""
    r = await client.patch("/api/quotes/raiz/pedido/presupuestos/b1", json={"material": "marmol carrara cd"})
    assert r.status_code == 200, r.text
    r = await client.patch("/api/quotes/raiz/pedido/presupuestos/b2", json={"material": "marmol carrara extra"})
    assert r.status_code == 200, r.text
    r = await client.post("/api/quotes/raiz/pedido/ambientes/bano/medidas", json={"descripcion": "Vanitory", "largo_mm": 1200, "ancho_mm": 550})
    assert r.status_code == 200, r.text


async def _q(db_session, qid):
    db_session.expire_all()
    return await db_session.get(Quote, qid)


async def test_el_pedido_incompleto_da_422_con_la_lista_y_no_guarda_nada(client, db_session):
    await guardar(db_session, _seis())
    antes = {qid: (await _q(db_session, qid)).quote_breakdown for qid in TODOS}
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": RESPUESTAS})
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "pedido_incompleto"
    codes = {(f["letra"], f["ambiente"], f["code"]) for f in d["faltantes"]}
    # el vanitory sin medida y los dos materiales por elegir (letras C y D) bloquean
    assert ("C", "bano", "falta_medida") in codes and ("D", "bano", "falta_medida") in codes
    assert any(f["quote_id"] == "b1" and f["code"] in ("material_ambiguo", "material_elegir") for f in d["faltantes"])
    assert all(set(f) == {"quote_id", "letra", "ambiente", "campo", "code", "mensaje"} for f in d["faltantes"])
    # ni siquiera lo que venía en el body quedó guardado: nada se escribió
    for qid in TODOS:
        assert (await _q(db_session, qid)).quote_breakdown == antes[qid], qid


async def test_un_solo_faltante_alcanza_para_no_confirmar(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    incompleta = [a for a in RESPUESTAS if a["clave"] != "quincho"] + [{"clave": "quincho", "respuestas": {"pileta": "No lleva", "zocalo": "No lleva"}}]
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": incompleta})
    assert r.status_code == 422
    f = r.json()["detail"]["faltantes"]
    assert [(x["letra"], x["ambiente"], x["campo"]) for x in f] == [("G", "quincho", "anafe")]
    assert (await _q(db_session, "qn")).quote_breakdown.get("context_defaults") is None


async def test_sin_el_borde_tampoco_se_confirma(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    sin_borde = [dict(a, respuestas={k: v for k, v in a["respuestas"].items() if k != "borde"}) for a in RESPUESTAS]
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": sin_borde})
    assert r.status_code == 422
    assert {(x["ambiente"], x["code"]) for x in r.json()["detail"]["faltantes"]} == {("cocina", "falta_borde"), ("isla", "falta_borde")}


async def test_el_caso_real_de_punta_a_punta(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    r = await client.post("/api/quotes/b2/pedido/confirmar", json={"ambientes": RESPUESTAS, "datos": {"plazo": "15 días"}})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["primero"] == "raiz"
    assert [(x["id"], x["letra"]) for x in j["presupuestos"]] == [
        ("raiz", "A"), ("c2", "B"), ("b1", "C"), ("b2", "D"), ("bb", "E"), ("lv", "F"), ("qn", "G")]
    db_session.expire_all()
    q = {qid: await db_session.get(Quote, qid) for qid in TODOS}
    # la obra queda igual en los 7 (4 ambientes de la cocina, el baño, el lavadero y el quincho)
    assert {x.project for x in q.values()} == {"Javi test - Rosario"}
    assert {x.localidad for x in q.values()} == {"Rosario"} and {x.quote_breakdown["plazo"] for x in q.values()} == {"15 días"}
    # el anafe SOLO en la cocina: la isla dijo que no, el quincho que no, y los baños y el lavadero no lo preguntan
    assert [(qid, q[qid].anafe) for qid in TODOS] == [(qid, qid in ("raiz", "c2")) for qid in TODOS]
    # cada ambiente guarda lo suyo: el zócalo del baño 1 (Sí, 7 cm) no pasa al baño 2 (No lleva)
    z = lambda qid, s, t: q[qid].quote_breakdown["dual_read_result"]["sectores"][s]["tramos"][t]["zocalos"]
    assert z("raiz", 0, 0)[0]["alto_m"] == 0.05 and z("c2", 0, 0)[0]["alto_m"] == 0.05
    assert z("raiz", 1, 0) == []                                # la barra (isla) está en otro ambiente: sin zócalo
    assert z("b1", 0, 0)[0]["alto_m"] == 0.07 and z("b2", 0, 0)[0]["alto_m"] == 0.07
    assert z("bb", 0, 0) == [] and z("lv", 0, 0) == []
    assert z("qn", 0, 0)[0]["alto_m"] == 0.05
    # pileta por ambiente: los baños distintos, cada uno con lo suyo
    assert (q["b1"].pileta, q["bb"].pileta, q["lv"].pileta, q["qn"].pileta) == ("apoyo", "empotrada_cliente", "empotrada_cliente", None)
    assert q["b1"].quote_breakdown["servicios_por_ambiente"] == {"bano": {"pileta": "De apoyo", "zocalo": "Sí, 7 cm"}}
    assert q["bb"].quote_breakdown["servicios_por_ambiente"] == {"bano": {"pileta": "Integrada", "zocalo": "No lleva"}}
    # el borde: frentín en la cocina → marca del cálculo + sector; la isla «No lleva»
    bd = q["raiz"].quote_breakdown
    assert bd["frentin"] is True and bd["regrueso"] is False
    secs = bd["dual_read_result"]["sectores"]
    assert (secs[0]["borde"], secs[1]["borde"]) == ("Frentín", "No lleva")
    assert q["lv"].quote_breakdown.get("frentin") is None and "borde" not in q["lv"].quote_breakdown["dual_read_result"]["sectores"][0]
    # el pedido quedó confirmado en lo suyo (la pantalla manda [CONTEXT_CONFIRMED] después)
    assert q["raiz"].quote_breakdown["context_defaults"] is not None and q["raiz"].colocacion is not None


async def test_confirmar_dos_veces_o_con_borradores_ya_guardados_da_lo_mismo(client, db_session):
    await guardar(db_session, _seis())
    await _completar(client)
    assert (await client.patch("/api/quotes/raiz/pedido", json={"ambientes": RESPUESTAS})).status_code == 200
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={})
    assert r.status_code == 200, r.text
    r2 = await client.post("/api/quotes/raiz/pedido/confirmar", json={})
    assert r2.status_code == 200 and r2.json()["primero"] == "raiz"


async def test_una_respuesta_invalida_en_el_body_no_guarda_nada(client, db_session):
    await guardar(db_session, _seis())
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"ambientes": [{"clave": "bano", "respuestas": {"pileta": "Con loro"}}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "respuesta_invalida"


async def test_un_pedido_de_la_vista_vieja_no_se_confirma_por_aca(client, db_session):
    db_session.add(Quote(id="viejo", client_name="X", project="p", material="Silestone", status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()
    r = await client.post("/api/quotes/viejo/pedido/confirmar", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "pedido_sin_ambientes"


async def test_el_confirm_de_siempre_sigue_igual_para_un_presupuesto_viejo(client, db_session):
    """`/context/confirm` usa ahora `_aplicar_contexto`: mismo resultado que antes."""
    S = [sector("s1", "cocina", "Cocina", [tramo("Mesada", 2.5, 0.6)])]
    db_session.add(Quote(id="v1", client_name="Ana", project="Casa", material="GRANITO NEGRO BRASIL", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": {"sectores": S}}))
    await db_session.commit()
    r = await client.post("/api/quotes/v1/context/confirm", json={"localidad": "Rosario", "anafe": True, "pileta": "Integrada", "zocalo": "Sí, 5 cm"})
    assert r.status_code == 200, r.text
    q = await _q(db_session, "v1")
    assert q.anafe is True and q.pileta == "empotrada_cliente" and q.localidad == "Rosario"
    assert q.quote_breakdown["zocalo"] == "Sí, 5 cm" and q.quote_breakdown["pileta"] == "Integrada"
    assert q.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"][0]["zocalos"][0]["alto_m"] == 0.05
    assert "frentin" not in q.quote_breakdown and "ambiente" not in q.quote_breakdown


def test_borde_efectos_de_la_config():
    bd = {"dual_read_result": {"sectores": [{"id": "s1", "tramos": [tramo("Mesada", 2.6, 0.6)]},
                                            {"id": "s2", "tramos": [tramo("Barra", 2.0, 1.0, "t2")]}]}}
    amb = [{"clave": "cocina", "sector_ids": ["s1"]}, {"clave": "isla", "sector_ids": ["s2"]}]
    aplicar_borde(bd, amb, {"cocina": {"borde": "Regrueso"}, "isla": {"borde": "Faldón"}})
    assert bd["regrueso"] is True and bd["frentin"] is True
    assert [s["borde"] for s in bd["dual_read_result"]["sectores"]] == ["Regrueso", "Faldón"]
    # lo que el pedido ya traía (regrueso del brief) no se pisa con un «No lleva» de otro ambiente
    bd = {"regrueso": True, "dual_read_result": {"sectores": [{"id": "s1", "tramos": [tramo("Mesada", 2.6, 0.6)]}]}}
    aplicar_borde(bd, [{"clave": "cocina", "sector_ids": ["s1"]}], {"cocina": {"borde": "No lleva"}})
    assert bd["regrueso"] is True and bd["frentin"] is False
    # sin respuesta de borde no se toca nada
    bd = {"dual_read_result": {"sectores": [{"id": "s1"}]}}
    aplicar_borde(bd, [{"clave": "cocina", "sector_ids": ["s1"]}], {"cocina": {"pileta": "No lleva"}})
    assert "frentin" not in bd and "borde" not in bd["dual_read_result"]["sectores"][0]
