"""Lo que el plano tiene escrito no queda «por confirmar»; lo derivado o que no coincide, sí."""
import copy
from pathlib import Path

import pdfplumber
import pytest

from app.modules.quote_engine import plano_ambientes as pa
from app.modules.quote_engine.despiece_summary import build_despiece_summary
from app.modules.quote_engine.precarga_plano import _ZOCALO_ZONA, _completar_zocalos, _plano, precargar
from app.modules.quote_engine.reparto_plano import recortar_lectura
from app.modules.quote_engine.scanned_plan_pieces import build_dual_result

PDF = Path(__file__).parent / "fixtures" / "plano-prueba-3-ambientes.pdf"
COTAS = [2.4, 1.8, 1.2, 0.9, 0.6, 0.5, 0.07, 0.05]


def _zoc(tramo, lado, alto):
    return {"tipo": "zocalo", "tramo": tramo, "lado": lado, "alto": alto}


MODELO = {"mesadas": [
    {"nombre": "Cocina - Mesada en L", "con_pileta": True,
     "tramos": [{"largo": [2.4], "ancho": [0.6]}, {"largo": [1.8], "ancho": [0.6], "menos": [0.6]}],
     "extras": [_zoc(1, "trasero", 0.07), _zoc(2, "trasero", 0.07)]},
    {"nombre": "Isla", "tramos": [{"largo": [1.8], "ancho": [0.9]}]},
    {"nombre": "Baño - Vanitory", "con_pileta": True, "tramos": [{"largo": [1.2], "ancho": [0.5]}],
     "extras": [_zoc(1, "trasero", 0.05), _zoc(1, "lateral izquierdo", 0.05), _zoc(1, "lateral derecho", 0.05)]},
]}


@pytest.fixture(scope="module")
def dual():
    with pdfplumber.open(PDF) as pdf:
        pagina = pa.leer_pagina(pdf.pages[0])
    d = build_dual_result(copy.deepcopy(MODELO), COTAS)
    pa.separar_sectores(d, pagina)
    precargar({"dual_read_result": d}, {}, [])
    return d


@pytest.mark.parametrize("claves, medidas", [(["cocina", "bano"], 1), (["cocina", "isla"], 1), (["isla", "bano"], 0)])
def test_solo_queda_por_confirmar_la_pata_restada(dual, claves, medidas):
    resumen = build_despiece_summary(recortar_lectura(copy.deepcopy(dual), claves))
    grupos = [g for g in resumen["gaps"] if g["kind"] == "medidas"]
    assert [(g["piece_ids"], g["reason"]) for g in grupos] == ([(["t2"], "1 medida por confirmar")] if medidas else [])


def _verificar(renglon, *piezas):
    """piezas = (largo del zócalo, alto). Devuelve el estado de cada una tras comparar con el renglón."""
    tramos = [{"id": f"t{i}", "largo_m": {"valor": ml}, "ancho_m": {"valor": 0.6},
               "zocalos": [{"tipo": "zocalo", "ml": ml, "alto_m": alto, "status": "UNANCHORED", "unanchored_reason": "x"}]}
              for i, (ml, alto) in enumerate(piezas)]
    bd = {"dual_read_result": {"sectores": [{"id": "s", "tramos": tramos}]}}
    _completar_zocalos(bd, ["s"], _ZOCALO_ZONA.fullmatch(_plano(renglon)))
    return [t["zocalos"][0]["status"] for t in tramos]


@pytest.mark.parametrize("renglon, piezas, estados", [
    ("Zocalo: h = 5 cm en fondo (1.20)", [(1.2, 0.05)], ["CONFIRMADO"]),
    ("Zocalo: h = 5 cm en fondo (1.20)", [(1.3, 0.05)], ["UNANCHORED"]),  # otro largo
    ("Zocalo: h = 5 cm en fondo (1.20)", [(1.2, 0.07)], ["UNANCHORED"]),  # otro alto
    ("Zocalo: h = 5 cm en fondo", [(1.2, 0.05)], ["UNANCHORED"]),  # sin paréntesis
    # el total cierra (4.20) pero los largos no
    ("Zocalo: h = 7 cm en fondo (2.40) y lateral izquierdo (1.80)", [(2.1, 0.07), (2.1, 0.07)], ["UNANCHORED"] * 2),
    # dos piezas de 1.80 y un solo lado escrito de 1.80: no se sabe cuál es
    ("Zocalo: h = 7 cm en fondo (1.80)", [(1.8, 0.07), (1.8, 0.07)], ["UNANCHORED"] * 2),
])
def test_solo_se_confirma_lo_que_coincide_pieza_por_pieza(renglon, piezas, estados):
    assert _verificar(renglon, *piezas) == estados


def test_los_avisos_que_son_la_unica_marca_se_dejan():
    data = {"mesadas": [{"nombre": "M", "tramos": [{"largo": [2.4], "ancho": [0.6]}],
                         "extras": [{"tipo": "zocalo", "tramo": 1, "lado": "trasero"}]}]}
    gaps = build_despiece_summary(build_dual_result(data, COTAS))["gaps"]
    assert gaps[0]["reason"] == "1 medida por confirmar" and "leído del plano" in gaps[0]["detail"][0]
