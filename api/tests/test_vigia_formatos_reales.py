"""Paso 0 del vigía: el motor tiene que leer el despiece tal como lo arman los caminos reales
(lector de planos, lector multi-crop, plano escaneado, chatbot y brief de texto), y los ids de sus
avisos tienen que ser los mismos que devuelve GET /quotes/{id}/pieces."""
import pytest

from app.modules.agent.router import _serialize_dual_read_to_pieces
from app.modules.quote_engine.dual_reader import reconcile
from app.modules.quote_engine.multi_crop_reader import _aggregate
from app.modules.quote_engine.scanned_plan_pieces import build_dual_result
from app.modules.quote_engine.text_parser import parsed_pieces_to_card
from app.modules.quote_engine.vigia import alertas_despiece, metricas_despiece
from app.modules.quote_engine.web_despiece import card_from_web_pieces


def _sector_modelo(tipo, largo, ancho, zocalos=()):
    return {"sectores": [{"id": "cocina", "tipo": tipo, "tramos": [{
        "id": "tramo_1", "descripcion": "Mesada cocina tramo 1", "largo_m": largo, "ancho_m": ancho,
        "m2": round(largo * ancho, 2), "zocalos": list(zocalos), "frentin": [], "regrueso": [], "notas": []}],
        "ambiguedades": [], "confident": 0.9}]}


def _ids_pantalla(card):
    return {p["id"] for p in _serialize_dual_read_to_pieces(card)}


def _chequear(card, esperado_m2, material="Silestone"):
    met = metricas_despiece(card)
    assert sum(met["m2_por_ambiente"].values()) == pytest.approx(esperado_m2, abs=0.01)
    al = alertas_despiece(card, material, False)
    assert {a["pieza_id"] for a in al if a["pieza_id"]} <= _ids_pantalla(card)
    return al


@pytest.mark.parametrize("tipo", ["cocina", "recta", "l", "u"])
def test_lector_dual_opus_sonnet_tipo_cocina_o_forma(tipo):
    # El lector tipa el sector con la forma de la mesada («recta», «l»…): cuenta como cocina.
    card = reconcile(_sector_modelo(tipo, 6.0, 0.6), _sector_modelo(tipo, 6.0, 0.6))
    al = _chequear(card, 3.6)
    assert [a["codigo"] for a in al if a["codigo"] == "LARGO_PIEZA"] == ["LARGO_PIEZA"]
    assert next(a for a in al if a["codigo"] == "LARGO_PIEZA")["ambiente"] == "cocina"
    assert next(a for a in al if a["codigo"] == "LARGO_PIEZA")["pieza_id"] == "tramo_1"


def test_lector_dual_sector_bano_con_vanitory_largo():
    card = reconcile(_sector_modelo("baño", 3.0, 0.5), _sector_modelo("baño", 3.0, 0.5))
    al = _chequear(card, 1.5)
    assert "LARGO_PIEZA" in [a["codigo"] for a in al]


def test_multi_crop_cocina_e_isla_con_ids_de_region():
    topo = {"view_type": "planta", "regions": [{"id": "R1", "sector": "cocina"}, {"id": "R2", "sector": "isla"}]}
    res = [{"region_id": "R1", "largo_m": 2.95, "ancho_m": 0.60}, {"region_id": "R2", "largo_m": 4.2, "ancho_m": 0.9}]
    card = _aggregate(topo, res)
    met = metricas_despiece(card)
    assert set(met["m2_por_ambiente"]) == {"cocina", "isla"}
    al = _chequear(card, 2.95 * 0.6 + 4.2 * 0.9)
    assert [(a["codigo"], a["pieza_id"]) for a in al if a["codigo"] == "LARGO_PIEZA"] == [("LARGO_PIEZA", "R2")]


def test_plano_escaneado_ids_t1_t2_con_zocalo_en_el_medio():
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [{"largo": [3.4], "ancho": [0.62]}, {"largo": [6.0], "ancho": [0.62]}],
                         "extras": [{"tipo": "zocalo", "alto": 0.07, "tramo": 1, "lado": "trasero"}]}]}
    card = build_dual_result(data, [3.4, 6.0, 0.62, 0.07])
    al = _chequear(card, 3.4 * 0.62 + 6.0 * 0.62)
    assert [a["pieza_id"] for a in al if a["codigo"] == "LARGO_PIEZA"] == ["t2"]


def test_chatbot_vanitory_de_3_m_y_cantidad():
    card = card_from_web_pieces([{"description": "Vanitory", "largo": 3.0, "prof": 0.5},
                                 {"description": "Zócalo", "largo": 3.0, "alto": 0.07},
                                 {"description": "Mesada cocina", "largo": 2.0, "prof": 0.6}], "Silestone")
    al = _chequear(card, 1.5 + 1.2)
    assert [(a["codigo"], a["pieza_id"], a["ambiente"]) for a in al if a["codigo"] == "LARGO_PIEZA"] == [("LARGO_PIEZA", "t1", "bano")]


def test_brief_de_texto_con_cantidad():
    card = parsed_pieces_to_card({"pieces": [{"description": "Mesada cocina", "largo": 2.0, "prof": 0.6, "quantity": 3}]}, "Silestone")
    assert metricas_despiece(card)["m2_por_ambiente"]["cocina"] == pytest.approx(3.6)


def test_tramo_sin_id_toma_el_mismo_id_que_la_pantalla():
    # Sin id, la pantalla lo llama t{n} contando también las filas de zócalo anteriores.
    zoc = {"ml": 3.0, "alto_m": 0.07}
    card = {"sectores": [{"id": "s", "tipo": "cocina", "tramos": [
        {"id": "a", "descripcion": "A", "largo_m": {"valor": 2.0}, "ancho_m": {"valor": 0.6}, "zocalos": [zoc, zoc]},
        {"descripcion": "B", "largo_m": {"valor": 6.0}, "ancho_m": {"valor": 0.6}}]}]}
    assert [p["id"] for p in metricas_despiece(card)["piezas"]] == ["a", "t4"]
    assert "t4" in _ids_pantalla(card)
