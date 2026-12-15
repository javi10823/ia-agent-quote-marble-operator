"""Paso 2 por ambiente · PR 3: escrituras del borrador (PATCH, materiales, DELETE de UN presupuesto, medidas)."""
import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import casos_ia  # noqa: F401  (registra la tabla que borra el DELETE)
from tests.pedido_fixtures import guardar, pedido_de_seis, quote, sector, tramo


async def _bd(db_session, qid):
    db_session.expire_all()
    return (await db_session.get(Quote, qid)).quote_breakdown


async def _q(db_session, qid):
    db_session.expire_all()
    return await db_session.get(Quote, qid)


def _amb(j, clave):
    return next(a for a in j["ambientes"] if a["clave"] == clave)


# ── PATCH: respuestas por ambiente ──────────────────────────────────────────────

async def test_responder_la_duda_de_un_bano_no_toca_al_otro_bano(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "bano-2", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm"}}]})
    assert r.status_code == 200, r.text
    assert _amb(r.json(), "bano-2")["dudas"][0]["valor"] == "Empotrada"
    assert _amb(r.json(), "bano")["dudas"][0]["valor"] is None
    assert (await _bd(db_session, "bb"))["servicios_por_ambiente"] == {"bano": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm"}}
    for qid in ("b1", "b2", "raiz", "c2", "lv", "qn"):  # ni el otro baño ni otros ambientes con la misma clave de config
        assert "servicios_por_ambiente" not in await _bd(db_session, qid), qid


async def test_la_respuesta_va_a_todos_los_materiales_de_su_ambiente_y_solo_a_ellos(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.patch("/api/quotes/c2/pedido", json={"ambientes": [
        {"clave": "cocina", "respuestas": {"pileta": "Integrada", "anafe": "Sí"}},
        {"clave": "isla", "respuestas": {"anafe": False, "borde": "Faldón"}}]})
    assert r.status_code == 200, r.text
    for qid in ("raiz", "c2"):
        assert (await _bd(db_session, qid))["servicios_por_ambiente"] == {
            "cocina": {"pileta": "Integrada", "anafe": True}, "isla": {"anafe": False, "borde": "Faldón"}}
    j = r.json()
    assert {d["servicio"]: d["valor"] for d in _amb(j, "isla")["dudas"]} == {"pileta": None, "anafe": "No", "borde": "Faldón"}


async def test_borrar_una_respuesta_y_validaciones(client, db_session):
    await guardar(db_session, pedido_de_seis())
    await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "lavadero", "respuestas": {"pileta": "Empotrada"}}]})
    r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "lavadero", "respuestas": {"pileta": None}}]})
    assert "servicios_por_ambiente" not in await _bd(db_session, "lv") or not (await _bd(db_session, "lv"))["servicios_por_ambiente"]
    bad = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "lavadero", "respuestas": {"pileta": "Con loro"}}]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "respuesta_invalida"
    bad = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "isla", "respuestas": {"zocalo": "No lleva"}}]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "duda_no_corresponde"
    bad = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "garage", "respuestas": {"pileta": "No lleva"}}]})
    assert bad.status_code == 404 and bad.json()["detail"]["code"] == "ambiente_no_encontrado"


# ── PATCH: datos generales ──────────────────────────────────────────────────────

async def test_los_datos_van_a_todos_los_presupuestos_y_la_obra_sigue_a_cliente_y_localidad(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.patch("/api/quotes/b1/pedido", json={"datos": {"cliente": "Ana Gómez", "localidad": "Funes", "plazo": "20 días"}})
    assert r.status_code == 200, r.text
    for qid in ("raiz", "c2", "b1", "b2", "bb", "lv", "qn"):
        q = await _q(db_session, qid)
        assert (q.client_name, q.localidad, q.project) == ("Ana Gómez", "Funes", "Ana Gómez - Funes"), qid
        assert q.quote_breakdown["plazo"] == "20 días" and q.quote_breakdown["project_source"] == "inferred"
    assert r.json()["datos"]["obra"] == {"valor": "Ana Gómez - Funes", "origen": "cliente_localidad"}


async def test_una_obra_escrita_queda_editada_y_ya_no_sigue_a_la_localidad(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"obra": "Casa Pérez"}})
    assert r.json()["datos"]["obra"] == {"valor": "Casa Pérez", "origen": "editado"}
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"localidad": "Funes"}})
    assert r.json()["datos"]["obra"] == {"valor": "Casa Pérez", "origen": "editado"}
    r = await client.patch("/api/quotes/raiz/pedido", json={"datos": {"obra": {"valor": "Javi test - Funes", "origen": "cliente_localidad"}}})
    assert r.json()["datos"]["obra"] == {"valor": "Javi test - Funes", "origen": "cliente_localidad"}


# ── materiales: agregar / copiar ────────────────────────────────────────────────

async def test_agregar_un_material_crea_un_presupuesto_mas_de_ese_ambiente(client, db_session):
    await guardar(db_session, pedido_de_seis())
    await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "lavadero", "respuestas": {"pileta": "Empotrada"}}]})
    r = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={"material": "silestone blanco norte"})
    assert r.status_code == 200, r.text
    lav = _amb(r.json(), "lavadero")
    assert [p["material"] for p in lav["presupuestos"]] == ["GRANITO GRIS MARA", "SILESTONE BLANCO NORTE"]
    nuevo = await _q(db_session, r.json()["creados"][0]["id"])
    assert nuevo.quote_breakdown["ambiente"] == {"clave": "lavadero", "etiqueta": "Lavadero", "orden": 4, "orden_material": 1}
    assert nuevo.quote_breakdown["servicios_por_ambiente"] == {"lavadero": {"pileta": "Empotrada"}}  # hereda lo ya contestado
    assert nuevo.parent_quote_id == "raiz" and nuevo.project == "Javi test - Rosario"
    # las letras de los ambientes siguientes se corren (las calcula el backend por orden de ambiente)
    assert [x["letra"] for x in _amb(r.json(), "quincho")["presupuestos"]] == ["H"]


async def test_el_mismo_material_puede_estar_en_dos_ambientes_pero_no_dos_veces_en_uno(client, db_session):
    await guardar(db_session, pedido_de_seis())
    ok = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={"material": "granito negro brasil"})
    assert ok.status_code == 200 and len(_amb(ok.json(), "lavadero")["presupuestos"]) == 2  # el quincho ya lo tenía
    again = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={"material": "granito negro brasil"})
    assert again.status_code == 200 and len(_amb(again.json(), "lavadero")["presupuestos"]) == 2 and again.json()["creados"] == []


async def test_material_fuera_del_catalogo_o_ambiguo_se_rechaza(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={"material": "mármol"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "material_no_en_catalogo"
    r = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={})
    assert r.status_code == 422


async def test_usar_los_de_otro_ambiente_agrega_los_que_faltan(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={"copiar_de": "cocina"})
    assert r.status_code == 200, r.text
    assert sorted(p["material"] for p in _amb(r.json(), "lavadero")["presupuestos"]) == sorted(
        ["GRANITO GRIS MARA", "SILESTONE BLANCO NORTE 20MM", "GRANITO BLANCO CEARA"])
    r2 = await client.post("/api/quotes/raiz/pedido/ambientes/lavadero/materiales", json={"copiar_de": "cocina"})
    assert r2.json()["creados"] == []  # agrega los que faltan: no repite
    # el baño con material por elegir no se copia
    r3 = await client.post("/api/quotes/raiz/pedido/ambientes/quincho/materiales", json={"copiar_de": "bano"})
    assert r3.json()["creados"] == []


async def test_elegir_el_material_de_un_presupuesto_que_lo_tenia_que_elegir(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.patch("/api/quotes/b1/pedido/presupuestos/b1", json={"material": "marmol carrara cd"})
    assert r.status_code == 200, r.text
    b1, b2 = _amb(r.json(), "bano")["presupuestos"]
    assert b1["material"] == "MARMOL CARRARA CD" and b1["material_estado"] == "ok" and b2["material_estado"] == "elegir"
    assert "elegir_material" not in (await _bd(db_session, "b1"))["ambiente"]
    rep = await client.patch("/api/quotes/b1/pedido/presupuestos/b2", json={"material": "marmol carrara cd"})
    assert rep.status_code == 409 and rep.json()["detail"]["code"] == "material_repetido"


# ── DELETE de UN presupuesto ────────────────────────────────────────────────────

async def test_borrar_la_raiz_no_borra_a_los_hermanos(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.delete("/api/quotes/raiz/pedido/presupuestos/raiz")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["eliminado"] == "raiz" and j["raiz_id"] == "c2" and j["quote_id_actual"] == "c2"
    assert (await db_session.execute(select(Quote).where(Quote.id == "raiz"))).scalar_one_or_none() is None
    db_session.expire_all()
    quedan = (await db_session.execute(select(Quote))).scalars().all()
    padres = {q.id: q.parent_quote_id for q in quedan}
    assert sorted(q.id for q in quedan) == ["b1", "b2", "bb", "c2", "lv", "qn"]
    assert padres["c2"] is None and all(v == "c2" for k, v in padres.items() if k != "c2")
    assert [x["letra"] for x in _amb(j, "cocina")["presupuestos"]] == ["A"]


async def test_nunca_se_borra_el_ultimo_presupuesto_de_un_ambiente(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.delete("/api/quotes/raiz/pedido/presupuestos/lv")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ultimo_del_ambiente"
    ok = await client.delete("/api/quotes/raiz/pedido/presupuestos/b2")
    assert ok.status_code == 200
    assert (await client.delete("/api/quotes/raiz/pedido/presupuestos/b1")).status_code == 409


async def test_un_presupuesto_ya_generado_no_se_quita(client, db_session):
    qs = pedido_de_seis()
    qs[1].status = QuoteStatus.VALIDATED
    await guardar(db_session, qs)
    r = await client.delete("/api/quotes/raiz/pedido/presupuestos/c2")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "presupuesto_generado"


async def test_borrar_un_hermano_limpia_el_aviso_de_otros_presupuestos(client, db_session):
    qs = pedido_de_seis()
    qs[0].quote_breakdown["dual_read_result"]["otros_presupuestos"] = [{"id": "c2", "material": "x"}, {"id": "lv", "material": "y"}]
    await guardar(db_session, qs)
    r = await client.delete("/api/quotes/raiz/pedido/presupuestos/c2")
    assert r.status_code == 200
    assert (await _bd(db_session, "raiz"))["dual_read_result"]["otros_presupuestos"] == [{"id": "lv", "material": "y"}]


async def test_el_delete_de_siempre_sigue_borrando_la_familia(client, db_session):
    """No se toca: `DELETE /quotes/{id}` es el de la vista vieja y borra todo."""
    await guardar(db_session, pedido_de_seis())
    r = await client.delete("/api/quotes/raiz")
    assert r.status_code == 200 and len(r.json()["deleted"]) == 7


# ── medidas ─────────────────────────────────────────────────────────────────────

async def test_cargar_la_medida_saca_falta_la_medida_en_todos_los_presupuestos_del_ambiente(client, db_session):
    await guardar(db_session, pedido_de_seis())
    r = await client.post("/api/quotes/raiz/pedido/ambientes/bano/medidas", json={"descripcion": "vanitory", "largo_mm": 1200, "ancho_mm": 550})
    assert r.status_code == 200, r.text
    bano = _amb(r.json(), "bano")
    assert bano["piezas"] == [{"descripcion": "Vanitory", "largo_m": 1.2, "ancho_m": 0.55, "falta_medida": False}]
    for p in bano["presupuestos"]:
        assert not any(f["code"] == "falta_medida" for f in p["faltantes"])
    for qid in ("b1", "b2"):
        dr = (await _bd(db_session, qid))["dual_read_result"]
        assert "piezas_sin_medida" not in dr["sectores"][0] and dr["sin_medida"] == [] and dr["m2_warning"] is None
        assert dr["sectores"][0]["m2_total"]["valor"] == 0.66
    # el segundo baño y la cocina no se enteran
    assert _amb(r.json(), "bano-2")["piezas"][0]["largo_m"] == 1.2
    assert (await _bd(db_session, "bb"))["dual_read_result"]["sectores"][0]["tramos"][0]["descripcion"] == "Vanitory visitas"


async def test_la_medida_va_al_sector_de_su_ambiente_y_se_valida(client, db_session):
    await guardar(db_session, pedido_de_seis())
    bad = await client.post("/api/quotes/raiz/pedido/ambientes/bano/medidas", json={"descripcion": "Bañera", "largo_mm": 1200, "ancho_mm": 550})
    assert bad.status_code == 404 and bad.json()["detail"]["code"] == "pieza_sin_medida_no_encontrada"
    bad = await client.post("/api/quotes/raiz/pedido/ambientes/bano/medidas", json={"descripcion": "Vanitory", "largo_mm": 0, "ancho_mm": 550})
    assert bad.status_code == 422
    # una pieza que ya tiene medida no se vuelve a cargar por acá
    bad = await client.post("/api/quotes/raiz/pedido/ambientes/cocina/medidas", json={"descripcion": "Mesada cocina", "largo_mm": 2000, "ancho_mm": 600})
    assert bad.status_code == 404


# ── límites de la propagación vieja y presupuestos viejos ───────────────────────

async def test_propagar_a_hermanos_no_cruza_entre_ambientes(db_session):
    from app.modules.agent.material_siblings import propagar_a_hermanos

    qs = pedido_de_seis()
    await guardar(db_session, qs)
    bd = dict(qs[4].quote_breakdown)  # el segundo baño
    bd["servicios_por_ambiente"] = {"bano": {"pileta": "Empotrada"}}
    bd["zocalo"] = "No lleva"
    tocados = await propagar_a_hermanos(db_session, qs[4], {"localidad": "Funes"}, bd)
    await db_session.commit()
    assert tocados == []  # es el único material de su ambiente: los demás son otros ambientes
    for qid in ("raiz", "c2", "b1", "b2", "lv", "qn"):
        assert "servicios_por_ambiente" not in await _bd(db_session, qid) and "zocalo" not in await _bd(db_session, qid)
    # dentro del mismo ambiente sí propaga
    b1 = await _q(db_session, "b1")
    bd2 = dict(b1.quote_breakdown)
    bd2["servicios_por_ambiente"] = {"bano": {"pileta": "De apoyo"}}
    tocados = await propagar_a_hermanos(db_session, b1, {}, bd2)
    await db_session.commit()
    assert tocados == ["b2"]
    assert (await _bd(db_session, "b2"))["pileta"] == "De apoyo"  # con un solo ambiente es la pileta común, como siempre
    assert "servicios_por_ambiente" not in await _bd(db_session, "bb")


async def test_los_presupuestos_viejos_siguen_propagando_como_siempre(db_session):
    from app.modules.agent.material_siblings import propagar_a_hermanos

    S = [sector("s1", "cocina", "Cocina", [tramo("M", 2, 0.6)])]
    a = Quote(id="va", client_name="X", project="p", material="Silestone", status=QuoteStatus.DRAFT, quote_breakdown={"dual_read_result": {"sectores": S}})
    b = Quote(id="vb", client_name="X", project="p", material="Granito", status=QuoteStatus.DRAFT, parent_quote_id="va", quote_kind="obra_material",
              quote_breakdown={"dual_read_result": {"sectores": S}})
    await guardar(db_session, [a, b])
    tocados = await propagar_a_hermanos(db_session, a, {"localidad": "Rosario"}, {"localidad": "Rosario", "plazo": "10 días"})
    await db_session.commit()
    assert tocados == ["vb"] and (await _q(db_session, "vb")).localidad == "Rosario"


async def test_endpoints_de_escritura_rechazan_presupuestos_de_la_vista_vieja(client, db_session):
    db_session.add(Quote(id="va", client_name="X", project="p", material="Silestone", status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()
    r = await client.patch("/api/quotes/va/pedido", json={"datos": {"cliente": "Z"}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "pedido_sin_ambientes"
    assert (await _q(db_session, "va")).client_name == "X"
