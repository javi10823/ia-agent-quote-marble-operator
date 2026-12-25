"""Paso 2 por ambiente · PR 2: GET /api/quotes/{id}/pedido y las letras estables."""
from datetime import timedelta

import pytest

from app.modules.quote_engine.pedido import armar_pedido, letra, ordenar
from tests.pedido_fixtures import T0, guardar, pedido_de_seis, quote, sector, tramo


def _pedido(quotes=None):
    return armar_pedido(quotes or pedido_de_seis(), "raiz")


def test_seis_ambientes_en_el_riel_con_la_isla_aparte():
    p = _pedido()
    assert p["vista"] == "nueva" and p["llave"] is True and p["raiz_id"] == "raiz"
    assert [(a["clave"], a["etiqueta"], a["orden"]) for a in p["ambientes"]] == [
        ("cocina", "Cocina", 1), ("isla", "Isla", 2), ("bano", "Baño", 3), ("bano-2", "Baño 2", 4),
        ("lavadero", "Lavadero", 5), ("quincho", "Quincho", 6)]


def test_la_isla_muestra_las_mismas_letras_que_la_cocina_y_tiene_sus_dudas():
    p = _pedido()
    cocina, isla = p["ambientes"][0], p["ambientes"][1]
    assert [x["letra"] for x in cocina["presupuestos"]] == ["A", "B"]
    assert [x["letra"] for x in isla["presupuestos"]] == ["A", "B"]
    assert cocina["comparte_con"] is None and isla["comparte_con"] == {"clave": "cocina", "etiqueta": "Cocina"}
    assert [d["servicio"] for d in cocina["dudas"]] == ["pileta", "zocalo", "anafe", "borde"]
    assert [d["servicio"] for d in isla["dudas"]] == ["pileta", "anafe", "borde"]
    assert [d["id"] for d in isla["dudas"]] == ["isla.pileta", "isla.anafe", "isla.borde"]
    assert [x["descripcion"] for x in cocina["piezas"]] == ["Mesada cocina"]
    assert [x["descripcion"] for x in isla["piezas"]] == ["Isla"]


def test_las_opciones_de_cada_duda_salen_de_la_config():
    p = _pedido()
    d = {x["servicio"]: x for x in p["ambientes"][0]["dudas"]}
    assert d["pileta"]["opciones"] == ["Empotrada", "De apoyo", "Integrada", "Integrada a 45", "Integrada desagüe oculto", "No lleva"]
    assert d["zocalo"]["opciones"] == ["No lleva", "Sí, 5 cm", "Sí, 7 cm", "Sí, 10 cm"]
    assert d["anafe"]["opciones"] == ["Sí", "No"]
    assert d["borde"]["opciones"] == ["No lleva", "Frentín", "Regrueso", "Faldón"]
    # el baño no pregunta anafe (config del ambiente) ni borde (`borde_en`)
    assert [x["servicio"] for x in p["ambientes"][2]["dudas"]] == ["pileta", "zocalo"]
    assert [x["servicio"] for x in p["ambientes"][5]["dudas"]] == ["pileta", "zocalo", "anafe"]  # quincho: anafe según la config


def test_opciones_por_ambiente_quitan_opciones(monkeypatch):
    from app.core import company_config
    cfg = dict(company_config.get_config())
    cfg["contexto_por_ambiente"] = {**cfg["contexto_por_ambiente"], "opciones_por_ambiente": {"bano": {"pileta": {"excluir": ["Integrada"]}}}}
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)
    p = _pedido()
    assert p["ambientes"][2]["dudas"][0]["opciones"] == ["Empotrada", "De apoyo", "No lleva"]
    assert "Integrada" in p["ambientes"][0]["dudas"][0]["opciones"]


def test_el_vanitory_sin_medida_es_un_pendiente_que_bloquea():
    p = _pedido()
    bano = p["ambientes"][2]
    assert bano["piezas"] == [{"descripcion": "Vanitory", "largo_m": None, "ancho_m": None, "falta_medida": True}]
    assert [x["material_estado"] for x in bano["presupuestos"]] == ["elegir", "elegir"]
    # 2 dudas sin contestar + 1 medida + 2 materiales a elegir
    assert bano["pendientes"] == 5
    for pr in bano["presupuestos"]:
        assert pr["estado"] == "faltan_datos"
        assert any(f["code"] == "falta_medida" and f["mensaje"] == "Falta la medida de Vanitory" for f in pr["faltantes"])
    assert p["ambientes"][3]["piezas"][0]["falta_medida"] is False


def test_pendientes_total_suma_dudas_materiales_medidas_y_datos():
    p = _pedido()
    por_amb = sum(a["pendientes"] for a in p["ambientes"])
    assert p["pendientes_total"] == por_amb + len(p["datos"]["pendientes"])
    # la isla comparte los presupuestos de la cocina: sus materiales no se cuentan dos veces
    cocina, isla = p["ambientes"][0], p["ambientes"][1]
    mats_cocina = sum(1 for x in cocina["presupuestos"] if x["material_estado"] != "ok")
    assert cocina["pendientes"] == 4 + mats_cocina and isla["pendientes"] == 3


def test_lo_contestado_se_muestra_como_valor():
    qs = pedido_de_seis()
    for q in qs[:2]:
        q.quote_breakdown["servicios_por_ambiente"] = {"cocina": {"pileta": "Integrada", "anafe": True}, "isla": {"anafe": False}}
    p = _pedido(qs)
    d = {x["id"]: x["valor"] for a in p["ambientes"][:2] for x in a["dudas"]}
    assert d["cocina.pileta"] == "Integrada" and d["cocina.anafe"] == "Sí" and d["isla.anafe"] == "No"
    assert d["cocina.zocalo"] is None and d["isla.pileta"] is None


def test_datos_generales_y_origen_de_la_obra():
    p = _pedido()
    assert p["datos"]["cliente"] == "Javi test" and p["datos"]["localidad"] == "Rosario"
    assert p["datos"]["obra"] == {"valor": "Javi test - Rosario", "origen": "cliente_localidad"}
    assert p["datos"]["obra_plantilla"] == "{cliente} - {localidad}"
    qs = pedido_de_seis()
    qs[0].project, qs[0].quote_breakdown["project_source"] = "Casa Pérez", "edited"
    assert _pedido(qs)["datos"]["obra"] == {"valor": "Casa Pérez", "origen": "editado"}
    qs = pedido_de_seis()
    qs[0].project, qs[0].quote_breakdown["project_source"] = "Casa Pérez", None
    assert _pedido(qs)["datos"]["obra"]["origen"] == "brief"
    qs = pedido_de_seis()
    qs[0].project, qs[0].localidad = "", None
    d = _pedido(qs)["datos"]
    assert d["obra"] == {"valor": "", "origen": "cliente_localidad"} and set(d["pendientes"]) == {"obra", "localidad"}


def test_las_letras_siguen_ambiente_material_y_alta_aunque_el_id_diga_otra_cosa():
    """Los ids son UUID: ordenar por id mezclaba B y C de un pedido a otro."""
    S = [sector("s1", "cocina", "Cocina", [tramo("M", 1, 1)])]
    qs = [
        quote("zzz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", S, minutos=0),
        quote("aaa", "cocina", 1, 1, "GRANITO BLANCO CEARA", S, minutos=0),
        quote("mmm", "bano", 2, 0, "GRANITO NEGRO BRASIL", S, minutos=0),
    ]
    p = armar_pedido(qs, "zzz")
    assert [(x["id"], x["letra"]) for a in p["ambientes"] for x in a["presupuestos"]] == [("zzz", "A"), ("aaa", "B"), ("mmm", "C")]
    # el orden no depende de cómo vengan de la base
    assert [q.id for q in ordenar(list(reversed(qs)))] == ["zzz", "aaa", "mmm"]


def test_con_el_mismo_orden_manda_la_alta_y_despues_el_id():
    S = [sector("s1", "cocina", "Cocina", [tramo("M", 1, 1)])]
    a = quote("id-9", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", S, minutos=0)
    b = quote("id-1", "cocina", 1, 0, "GRANITO BLANCO CEARA", S, minutos=5)
    assert [q.id for q in ordenar([b, a])] == ["id-9", "id-1"]
    b.created_at = a.created_at
    assert [q.id for q in ordenar([a, b])] == ["id-1", "id-9"]  # empate total: el id solo desempata


def test_letras_mas_alla_de_la_z():
    assert [letra(i) for i in (0, 25, 26, 27, 51, 52)] == ["A", "Z", "AA", "AB", "AZ", "BA"]


def test_el_presupuesto_listo_no_tiene_faltantes():
    qs = pedido_de_seis()
    lv = next(q for q in qs if q.id == "lv")
    lv.quote_breakdown["servicios_por_ambiente"] = {"lavadero": {"pileta": "Empotrada", "zocalo": "No lleva"}}
    p = _pedido(qs)
    pres = p["ambientes"][4]["presupuestos"][0]
    assert pres["faltantes"] == [] and pres["estado"] == "listo" and pres["material_estado"] == "ok"
    assert p["ambientes"][4]["pendientes"] == 0


async def test_endpoint_devuelve_el_pedido_desde_cualquier_presupuesto(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.get("/api/quotes/b2/pedido")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["raiz_id"] == "raiz" and len(j["ambientes"]) == 6
    assert [x["letra"] for a in j["ambientes"] for x in a["presupuestos"] if a["comparte_con"] is None] == list("ABCDEFG")
    assert (await client.get("/api/quotes/no-existe/pedido")).status_code == 404


async def test_un_presupuesto_viejo_sin_ambiente_sigue_con_la_vista_de_antes(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    db_session.add(Quote(id="viejo-a", client_name="X", project="Cocina", material="Silestone", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": {"sectores": [sector("s1", "cocina", "Cocina", [tramo("M", 1, 1)])]}}))
    db_session.add(Quote(id="viejo-b", client_name="X", project="Cocina", material="Granito", status=QuoteStatus.DRAFT,
                         parent_quote_id="viejo-a", quote_breakdown={"dual_read_result": {"sectores": [sector("s1", "cocina", "Cocina", [tramo("M", 1, 1)])]}}))
    await db_session.commit()
    for qid in ("viejo-a", "viejo-b"):
        r = await client.get(f"/api/quotes/{qid}/pedido")
        assert r.status_code == 200 and r.json() == {"vista": "vieja"}
    # y lo demás del presupuesto viejo no cambia
    assert (await client.get("/api/quotes/viejo-a")).status_code == 200


async def test_los_presupuestos_sin_ambiente_de_la_familia_se_avisan_pero_no_entran_al_riel(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    qs = pedido_de_seis()
    qs.append(Quote(id="raro", client_name="X", project="p", material="Granito", status=QuoteStatus.DRAFT, parent_quote_id="raiz",
                    quote_breakdown={"dual_read_result": {"sectores": []}}))
    await guardar(db_session, qs)
    j = (await client.get("/api/quotes/raiz/pedido")).json()
    assert j["sin_ambiente"] == ["raro"] and len(j["ambientes"]) == 6
