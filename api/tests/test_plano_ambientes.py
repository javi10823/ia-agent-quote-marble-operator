"""Un plano con cocina, isla y baño: cada pieza y cada texto van a su ambiente (plano de prueba del 24/12).

La lectura de las piezas está congelada como la devolvió producción (un solo sector «cocina»); no llama al modelo.
"""
import copy
from pathlib import Path

import pdfplumber
import pytest

from app.modules.agent.router import _serialize_dual_read_to_pieces
from app.modules.quote_engine import plano_ambientes as pa
from app.modules.quote_engine.context_requirements import aplicar_servicios_por_ambiente, ambientes_del_quote
from app.modules.quote_engine.piece_edit import add_piece
from app.modules.quote_engine.precarga_plano import precargar
from app.modules.quote_engine.precarga_rotulo import leer_rotulo

PDF = Path(__file__).parent / "fixtures" / "plano-prueba-3-ambientes.pdf"


def _z(lado, ml, alto):
    return {"tipo": "zocalo", "lado": lado, "ml": ml, "alto_m": alto, "m2": round(ml * alto, 2), "quantity": 1}


def _t(i, desc, largo, ancho, zocalos=()):
    f = lambda v: {"valor": v, "status": "CONFIRMADO"}  # noqa: E731
    return {"id": i, "descripcion": desc, "largo_m": f(largo), "ancho_m": f(ancho), "m2": f(round(largo * ancho, 3)),
            "zocalos": list(zocalos), "frentin": [], "regrueso": []}


def _lectura():
    return {"source": "SCANNED_PIECES", "sectores": [{"id": "sector_cocina", "tipo": "cocina", "ambiguedades": [], "tramos": [
        _t("t1", "Cocina - Mesada en L — tramo 1 (con pileta)", 2.4, 0.6, [_z("trasero", 2.4, 0.07)]),
        _t("t2", "Cocina - Mesada en L — tramo 2", 1.2, 0.6, [_z("trasero", 1.8, 0.07)]),
        _t("t3", "Isla", 1.8, 0.9),
        _t("t4", "Baño - Vanitory (con pileta)", 1.2, 0.5, [_z("trasero", 1.2, 0.05), _z("cabecera", 0.5, 0.05)]),
    ]}]}


@pytest.fixture(scope="module")
def pagina():
    with pdfplumber.open(PDF) as pdf:
        return pa.leer_pagina(pdf.pages[0])


def _bd(pagina, pedidos=()):
    dual = _lectura()
    pa.separar_sectores(dual, pagina)
    bd, cols = {"dual_read_result": dual}, {}
    precargar(bd, cols, list(pedidos))
    return bd, cols


def _zocalos(bd, clave):
    return [z for s in bd["dual_read_result"]["sectores"] if s["tipo"] == clave for t in s["tramos"] for z in t["zocalos"]]


def test_recuadros_y_rotulo(pagina):
    zonas = {z["clave"]: z for z in pagina["zonas"]}
    assert sorted(zonas) == ["bano", "cocina", "isla"]
    assert not any("trazos" in r for r in zonas["cocina"]["renglones"])
    rot = leer_rotulo(pagina["renglones"])
    assert (rot["client_name"], rot["project"]) == ("Laura Benitez", "Casa Benitez - Funes")
    assert "material" not in rot


def test_tres_sectores_con_sus_piezas(pagina):
    dual = _lectura()
    pa.separar_sectores(dual, pagina)
    assert {s["id"]: [t["id"] for t in s["tramos"]] for s in dual["sectores"]} == {
        "sector_cocina": ["t1", "t2"], "sector_isla": ["t3"], "sector_bano": ["t4"]}


def test_servicios_de_cada_ambiente(pagina):
    bd, cols = _bd(pagina)
    spa = bd["servicios_por_ambiente"]
    assert spa["cocina"] == {"pileta": "Empotrada", "zocalo": "Sí, 7 cm", "anafe": True}
    assert spa["isla"] == {"pileta": "No lleva", "anafe": False}
    assert spa["bano"] == {"pileta": "Integrada", "zocalo": "Sí, 5 cm"}
    assert all(o["de"] == "plano" for o in bd["servicios_origen"].values())
    assert sorted(z["ml"] for z in _zocalos(bd, "bano")) == [0.5, 0.5, 1.2]
    assert sorted(z["ml"] for z in _zocalos(bd, "cocina")) == [1.8, 2.4]
    assert _zocalos(bd, "isla") == []


def test_releer_no_duplica_zocalos(pagina):
    bd, cols = _bd(pagina)
    precargar(bd, cols, [])
    assert len(_zocalos(bd, "bano")) == 3


def test_la_respuesta_del_operador_manda_sobre_los_zocalos_del_plano(pagina):
    bd, cols = _bd(pagina)
    spa = copy.deepcopy(bd["servicios_por_ambiente"])
    ambientes = ambientes_del_quote(bd)
    for respuesta, esperados in (("No lleva", []), ("Sí, 10 cm", [0.1, 0.1, 0.1]), ("Sí, 5 cm", [0.05, 0.05, 0.05])):
        spa["bano"]["zocalo"] = respuesta
        aplicar_servicios_por_ambiente(bd, cols, spa, ambientes)
        assert [z["alto_m"] for z in _zocalos(bd, "bano")] == esperados


def test_lo_que_escribio_el_operador_gana(pagina):
    bd, _ = _bd(pagina, ["baño: pileta de apoyo"])
    assert bd["servicios_por_ambiente"]["bano"]["pileta"] == "De apoyo"
    assert bd["servicios_origen"]["bano.pileta"]["de"] == "pedido"


def test_operador_contradice_el_dibujo_se_pregunta(pagina):
    bd, _ = _bd(pagina, ["en el baño sin zócalo"])
    assert "zocalo" not in bd["servicios_por_ambiente"]["bano"]  # el plano lo dibuja: no se elige solo


def test_nombres_que_no_dicen_el_ambiente_no_se_separan(pagina):
    dual = _lectura()
    dual["sectores"][0]["tramos"][2]["descripcion"] = "Mesada 3"
    pa.separar_sectores(dual, pagina)
    assert len(dual["sectores"]) == 1 and "textos_por_ambiente" not in dual
    assert "no se pudieron separar" in dual["sectores"][0]["ambiguedades"][-1]["texto"]


def test_medidas_que_no_estan_en_el_recuadro_no_se_separan(pagina):
    dual = _lectura()
    dual["sectores"][0]["tramos"][2] = _t("t3", "Isla", 3.33, 0.77)
    pa.separar_sectores(dual, pagina)
    assert len(dual["sectores"]) == 1


def test_un_solo_ambiente_queda_igual():
    dual = _lectura()
    dual["sectores"][0]["tramos"] = dual["sectores"][0]["tramos"][:2]
    antes = copy.deepcopy(dual)
    pa.separar_sectores(dual, None)
    assert dual == antes


def test_foto_sin_recuadros_separa_por_nombre():
    dual = _lectura()
    pa.separar_sectores(dual, None)
    assert [s["tipo"] for s in dual["sectores"]] == ["cocina", "isla", "bano"]
    assert "textos_por_ambiente" not in dual


def test_despiece_por_ambiente_y_agregar_en_el_suyo(pagina):
    dual = _lectura()
    pa.separar_sectores(dual, pagina)
    piezas = _serialize_dual_read_to_pieces(dual)
    assert list(dict.fromkeys(p["ambiente_etiqueta"] for p in piezas)) == ["Cocina", "Isla", "Baño"]
    ids = []
    for ambiente in ("sector_bano", "sector_isla", "sector_bano"):
        nuevo, error = add_piece(dual, {"type": "encimera", "width_mm": 500, "ambiente": ambiente})
        assert error is None
        ids.append(nuevo)
    assert len(set(ids)) == 3 and len(dual["sectores"][2]["tramos"]) == 3


def test_sin_recuadros_y_con_notas_sueltas_no_se_separa():
    dual = _lectura()
    pa.separar_sectores(dual, None, ["Zócalo h=5cm", "Pileta Johnson"])
    assert [s["id"] for s in dual["sectores"]] == ["sector_cocina"] and not dual["sectores"][0]["ambiguedades"]


def test_sin_recuadros_y_texto_que_nombra_el_ambiente_si_se_separa():
    dual = _lectura()
    pa.separar_sectores(dual, None, ["baño: pileta integrada"])
    assert len(dual["sectores"]) == 3


@pytest.mark.parametrize("dicho", ["cocina con hornallas", "lleva cocina a gas", "placa de inducción"])
def test_anafe_con_otro_nombre_se_pregunta(pagina, dicho):
    dual = _lectura()
    pa.separar_sectores(dual, pagina)
    dual["textos_por_ambiente"]["isla"] = [*dual["textos_por_ambiente"]["isla"], dicho]
    bd = {"dual_read_result": dual}
    precargar(bd, {}, [])
    assert "anafe" not in bd["servicios_por_ambiente"]["isla"]


def _anafes(pagina, pedidos=(), sueltas=()):
    dual = _lectura()
    pa.separar_sectores(dual, pagina)
    dual["textos_por_ambiente"]["cocina"] = [r for r in dual["textos_por_ambiente"]["cocina"] if "nafe" not in r]
    dual["circulos_por_ambiente"]["cocina"] = 0
    dual["textos_generales"] = list(sueltas)
    bd = {"dual_read_result": dual}
    precargar(bd, {}, list(pedidos))
    spa = bd["servicios_por_ambiente"]
    return spa["cocina"].get("anafe"), spa["isla"].get("anafe")


def test_el_anafe_de_la_cocina_no_hace_preguntar_por_la_isla(pagina):
    assert _anafes(pagina, ["cocina con anafe a gas"])[1] is False


def test_anafe_anotado_fuera_de_los_recuadros_es_de_la_cocina(pagina):
    assert _anafes(pagina, sueltas=["Anafe a gas"]) == (True, False)
    assert _anafes(pagina, sueltas=["Con hornallas"]) == (None, False)  # no se entiende: se pregunta


def test_isla_dentro_del_recuadro_de_la_cocina_se_separa_igual(pagina):
    sin_isla = {**pagina, "zonas": [z for z in pagina["zonas"] if z["clave"] != "isla"]}
    dual = _lectura()
    pa.separar_sectores(dual, sin_isla, ["Pileta empotrada", "Bacha integrada"])  # notas de adentro de los recuadros
    assert [s["tipo"] for s in dual["sectores"]] == ["cocina", "isla", "bano"]


@pytest.mark.parametrize("nota", ["Anafe en la isla", "Isla: con anafe"])
def test_nota_suelta_que_nombra_la_isla_no_la_deja_sin_anafe(pagina, nota):
    assert _anafes(pagina, sueltas=[nota])[1] is not False


@pytest.mark.parametrize("pileta_en, se_carga", [("t3", False), ("t1", True)])
def test_recuadro_compartido_no_cobra_la_pileta_dos_veces(pagina, pileta_en, se_carga):
    cocina = next(z for z in pagina["zonas"] if z["clave"] == "cocina")
    zonas = [{**cocina, "numeros": [*cocina["numeros"], 1.8, 0.9]} if z["clave"] == "cocina" else z
             for z in pagina["zonas"] if z["clave"] != "isla"]
    dual = _lectura()
    for t in dual["sectores"][0]["tramos"][:3]:
        t["descripcion"] = t["descripcion"].replace(" (con pileta)", "") + (" (con pileta)" if t["id"] == pileta_en else "")
    pa.separar_sectores(dual, {**pagina, "zonas": zonas})
    bd = {"dual_read_result": dual}
    precargar(bd, {}, [])
    spa = bd["servicios_por_ambiente"]
    assert ("pileta" in spa["cocina"]) is se_carga
    assert "anafe" not in spa["cocina"]
