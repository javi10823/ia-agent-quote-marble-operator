"""Pileta, zócalo y anafe POR AMBIENTE: cocina y baño en el mismo pedido no comparten respuestas."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.text_parser import parsed_pieces_to_card


def _pieza(desc, largo, prof, amb=None):
    return {"description": desc, "largo": largo, "prof": prof, **({"ambiente": amb} if amb else {})}


# El pedido real de Javi: mesada de cocina, isla y vanitory de baño.
PIEZAS_COCINA_BANO = [_pieza("Mesada cocina", 2.5, 0.6, "cocina"), _pieza("Isla", 2.0, 1.0, "isla"),
                      _pieza("Vanitory baño", 1.0, 0.55, "baño")]


def _bd(piezas=PIEZAS_COCINA_BANO):
    return {"dual_read_result": parsed_pieces_to_card({"pieces": piezas})}


# ── Lectura: un sector por ambiente ────────────────────────────────────────
def test_cocina_isla_y_bano_quedan_en_tres_ambientes():
    card = parsed_pieces_to_card({"pieces": PIEZAS_COCINA_BANO})
    assert [(s["tipo"], len(s["tramos"])) for s in card["sectores"]] == [("cocina", 1), ("isla", 1), ("bano", 1)]
    assert card["sectores"][2]["etiqueta"] == "Baño"


def test_sin_ambientes_en_el_brief_queda_el_sector_unico_de_siempre():
    card = parsed_pieces_to_card({"pieces": [_pieza("Mesada", 2.0, 0.6)]})
    assert [(s["id"], s["tipo"]) for s in card["sectores"]] == [("sector_1", "cocina")]


@pytest.mark.parametrize("texto,clave", [("cocina", "cocina"), ("isla", "isla"), ("Vanitory", "bano"), ("baño de servicio", "bano"),
                                          ("lavadero", "lavadero"), ("parrilla", "quincho"), ("terraza", "_otro"), ("", "cocina")])
def test_el_ambiente_se_normaliza_con_los_sinonimos_de_la_config(texto, clave):
    assert cr.normalizar_ambiente(texto) == clave


def test_ambientes_del_presupuesto():
    amb = cr.ambientes_del_quote(_bd())
    assert [a["clave"] for a in amb] == ["cocina", "isla", "bano"]
    assert "anafe" in amb[0]["servicios"] and "anafe" in amb[1]["servicios"] and "anafe" not in amb[2]["servicios"]
    assert "zocalo" not in amb[1]["servicios"]  # la isla no lleva zócalo
    assert cr.modo_por_ambiente(amb) and not cr.modo_por_ambiente(amb[:1])


# ── Paso 2: se pregunta una vez por ambiente ───────────────────────────────
class _Q:
    def __init__(self, bd):
        self.quote_breakdown = bd
        self.client_name, self.project, self.material, self.localidad = "A", "B", "Silestone Blanco Norte", "Rosario"
        self.anafe = None
        self.pileta = None
        self.colocacion = True


@pytest.fixture(autouse=True)
def _catalogo(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: True)


def _codes(ctx):
    return [(f["code"], f.get("ambiente")) for f in cr.faltantes(ctx)["faltantes"]]


def test_con_cocina_y_bano_pregunta_pileta_y_zocalo_de_cada_uno():
    ctx = cr.contexto_desde_quote(_Q(_bd()))
    ctx["anafe"] = True
    f = _codes(ctx)
    assert ("falta_pileta", "cocina") in f and ("falta_pileta", "isla") in f and ("falta_pileta", "bano") in f
    assert ("falta_zocalo", "cocina") in f and ("falta_zocalo", "bano") in f
    assert not any(c == ("falta_pileta", None) or c == ("falta_zocalo", None) for c in f)  # no pide la global


def test_el_bano_no_pregunta_anafe_y_con_un_solo_ambiente_con_anafe_queda_global():
    ctx = cr.contexto_desde_quote(_Q(_bd([_pieza("Mesada cocina", 2.5, 0.6, "cocina"), _pieza("Vanitory baño", 1.0, 0.55, "baño")])))
    f = _codes(ctx)
    assert ("falta_anafe", None) in f and not any(c[0] == "falta_anafe" and c[1] for c in f)


def test_cocina_e_isla_preguntan_el_anafe_cada_una_y_el_bano_no():
    f = _codes(cr.contexto_desde_quote(_Q(_bd())))
    assert ("falta_anafe", "cocina") in f and ("falta_anafe", "isla") in f and ("falta_anafe", "bano") not in f
    assert ("falta_zocalo", "isla") not in f


def test_contestado_cada_ambiente_no_falta_nada():
    ctx = cr.contexto_desde_quote(_Q(_bd()))
    ctx["anafe"] = True
    ctx["servicios_por_ambiente"] = {"cocina": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": True},
                                     "isla": {"pileta": "No lleva", "anafe": False},
                                     "bano": {"pileta": "De apoyo", "zocalo": "Sí, 5 cm"}}
    assert cr.faltantes(ctx)["ok"]


def test_contestar_solo_la_cocina_deja_pendiente_el_bano():
    ctx = cr.contexto_desde_quote(_Q(_bd()))
    ctx["anafe"] = True
    ctx["servicios_por_ambiente"] = {"cocina": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": True},
                                     "isla": {"pileta": "No lleva", "anafe": False}}
    assert _codes(ctx) == [("falta_pileta", "bano"), ("falta_zocalo", "bano")]


def test_con_un_solo_ambiente_todo_sigue_igual_que_antes():
    ctx = cr.contexto_desde_quote(_Q(_bd([_pieza("Mesada", 2.0, 0.6)])))
    f = _codes(ctx)
    assert ("falta_pileta", None) in f and ("falta_zocalo", None) in f


def test_tres_ambientes_con_dos_que_llevan_anafe_lo_pregunta_por_ambiente():
    bd = _bd([_pieza("Mesada", 2, .6, "cocina"), _pieza("Parrilla", 2, .6, "quincho"), _pieza("Vanitory", 1, .5, "baño")])
    ctx = cr.contexto_desde_quote(_Q(bd))
    f = _codes(ctx)
    assert ("falta_anafe", "cocina") in f and ("falta_anafe", "quincho") in f and ("falta_anafe", "bano") not in f


# ── Lo que lee el cálculo ──────────────────────────────────────────────────
def test_cocina_empotrada_y_bano_de_apoyo_cobra_los_dos_agujeros():
    r = cr.servicios_para_calculo({"cocina": {"pileta": "Empotrada"}, "bano": {"pileta": "De apoyo"}})
    assert (r["pileta"], r["pileta_qty"], r["pileta_apoyo_extra"]) == ("empotrada_cliente", 1, 1)


def test_todas_en_no_lleva_no_cobra_pileta():
    r = cr.servicios_para_calculo({"cocina": {"pileta": "No lleva"}, "bano": {"pileta": "No lleva"}})
    assert r["hay_respuesta"] and (r["pileta"], r["pileta_qty"], r["pileta_apoyo_extra"]) == (None, 0, 0)


def test_solo_piletas_de_apoyo_son_n_de_apoyo():
    r = cr.servicios_para_calculo({"bano": {"pileta": "De apoyo", "pileta_qty": 2}, "lavadero": {"pileta": "De apoyo"}})
    assert (r["pileta"], r["pileta_qty"]) == ("apoyo", 3)


def test_dos_anafes_en_dos_ambientes():
    r = cr.servicios_para_calculo({"cocina": {"anafe": True}, "quincho": {"anafe": True}, "bano": {}})
    assert r["anafe"] and r["anafe_qty"] == 2


def test_zocalo_solo_en_el_ambiente_que_dice_si_y_nunca_en_la_isla():
    bd = _bd()
    amb = cr.ambientes_del_quote(bd)
    cols: dict = {}
    cr.aplicar_servicios_por_ambiente(bd, cols, {"cocina": {"pileta": "Empotrada", "zocalo": "No lleva"},
                                                 "bano": {"pileta": "No lleva", "zocalo": "Sí, 5 cm"}}, amb)
    tramos = {t["descripcion"]: t for s in bd["dual_read_result"]["sectores"] for t in s["tramos"]}
    assert tramos["Vanitory baño"]["zocalos"] and not tramos["Mesada cocina"]["zocalos"]
    cr_bd = cr.aplicar_servicios_por_ambiente
    bd2 = _bd()
    cr_bd(bd2, {}, {"cocina": {"pileta": "No lleva", "zocalo": "Sí, 5 cm"}, "bano": {"pileta": "No lleva", "zocalo": "No lleva"}}, cr.ambientes_del_quote(bd2))
    t2 = {t["descripcion"]: t for s in bd2["dual_read_result"]["sectores"] for t in s["tramos"]}
    assert t2["Mesada cocina"]["zocalos"] and not t2["Isla"]["zocalos"] and not t2["Vanitory baño"]["zocalos"]
    assert "Cocina: Sí, 5 cm" in bd2["zocalo"] and "Baño: No lleva" in bd2["zocalo"]


# ── Endpoint ───────────────────────────────────────────────────────────────
async def _seed(db_session, bd):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="Javi", project="cocina", status=QuoteStatus.DRAFT, quote_breakdown=bd))
    await db_session.commit()
    return qid


@pytest.mark.asyncio
async def test_confirmar_pedido_de_cocina_y_bano_pide_cada_ambiente(client, db_session, monkeypatch):
    monkeypatch.setattr(cr, "_material_valido", lambda n: True)
    qid = await _seed(db_session, _bd())
    base = {"material": "Silestone Blanco Norte", "localidad": "Rosario", "anafe": True}
    r = await client.post(f"/api/quotes/{qid}/context/confirm", json=base)
    assert r.status_code == 422
    falta = r.json()["detail"]["faltantes"]
    assert {(f["code"], f.get("ambiente")) for f in falta} == {
        ("falta_pileta", "cocina"), ("falta_pileta", "isla"), ("falta_pileta", "bano"),
        ("falta_zocalo", "cocina"), ("falta_zocalo", "bano"), ("falta_anafe", "cocina"), ("falta_anafe", "isla")}
    r = await client.post(f"/api/quotes/{qid}/context/confirm", json={**base, "ambientes": [
        {"clave": "cocina", "pileta": "Empotrada", "zocalo": "No lleva", "anafe": True},
        {"clave": "isla", "pileta": "No lleva", "anafe": False},
        {"clave": "bano", "pileta": "De apoyo", "zocalo": "Sí, 5 cm"}]})
    assert r.status_code == 200, r.text
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.pileta == "empotrada_cliente"
    assert q.quote_breakdown["servicios_por_ambiente"]["bano"] == {"pileta": "De apoyo", "zocalo": "Sí, 5 cm"}
    assert q.quote_breakdown["pileta_qty_cero"] is False


# ── Una descripción («liso blancos») no es otro material: no hace perder el baño ──
def test_una_descripcion_de_color_no_manda_el_vanitory_a_otro_material():
    from app.modules.quote_engine.text_parser import split_by_material
    piezas = [{"description": "Mesada cocina", "largo": 2.5, "prof": 0.6, "material": "Granito Gris Mara Extra 2 Esp", "ambiente": "cocina"},
              {"description": "Vanitory", "largo": 1.0, "prof": 0.55, "material": "liso blancos", "ambiente": "baño"}]
    keep, otros = split_by_material(piezas, "Granito Gris Mara Extra 2 Esp")
    assert [p["description"] for p in keep] == ["Mesada cocina", "Vanitory"] and otros == []


def test_dos_materiales_reales_siguen_separandose():
    from app.modules.quote_engine.text_parser import split_by_material
    piezas = [{"description": "Mesada", "largo": 2, "prof": .6, "material": "Silestone Blanco Norte"},
              {"description": "Parrilla", "largo": 1, "prof": .6, "material": "Granito Negro Brasil"}]
    keep, otros = split_by_material(piezas, "Silestone Blanco Norte")
    assert [p["description"] for p in keep] == ["Mesada"] and otros[0]["material"] == "Granito Negro Brasil"
