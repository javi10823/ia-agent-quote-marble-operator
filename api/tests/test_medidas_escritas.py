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
    ("Zocalo: h = 5 cm en fondo (1.20)", [(1.3, 0.05)], ["CONFIRMADO"]),  # otro largo: se pone el escrito (1.20)
    ("Zocalo: h = 5 cm en fondo (1.20)", [(1.2, 0.07)], ["UNANCHORED"]),  # otro alto
    ("Zocalo: h = 5 cm en fondo", [(1.2, 0.05)], ["UNANCHORED"]),  # sin paréntesis
    # el total cierra (4.20) pero los largos no
    ("Zocalo: h = 7 cm en fondo (2.40) y lateral izquierdo (1.80)", [(2.1, 0.07), (2.1, 0.07)], ["UNANCHORED"] * 2),
])
def test_solo_se_confirma_lo_que_coincide_pieza_por_pieza(renglon, piezas, estados):
    assert _verificar(renglon, *piezas) == estados


def test_los_avisos_que_son_la_unica_marca_se_dejan():
    data = {"mesadas": [{"nombre": "M", "tramos": [{"largo": [2.4], "ancho": [0.6]}],
                         "extras": [{"tipo": "zocalo", "tramo": 1, "lado": "trasero"}]}]}
    gaps = build_despiece_summary(build_dual_result(data, COTAS))["gaps"]
    assert gaps[0]["reason"] == "1 medida por confirmar" and "leído del plano" in gaps[0]["detail"][0]


def _zocalos(renglon, *tramos):
    """tramos = lista de (largo_m, [(largo del zócalo, alto)]). Devuelve (aviso, largos que quedan, notas)."""
    ts, notas = [], []
    for i, (largo, zs) in enumerate(tramos):
        ts.append({"id": f"t{i}", "descripcion": f"T{i}", "largo_m": {"valor": largo}, "ancho_m": {"valor": 0.6},
                   "zocalos": [{"tipo": "zocalo", "lado": "trasero", "ml": ml, "alto_m": alto, "status": "UNANCHORED",
                                "origen": "IA_PLANO"} for ml, alto in zs]})
        notas += [f"T{i}: zocalo {ml:.2f} × {alto:.2f} m leído del plano" for ml, alto in zs]
    s = {"id": "s", "tramos": ts, "ambiguedades": notas}
    aviso = _completar_zocalos({"dual_read_result": {"sectores": [s]}}, ["s"], _ZOCALO_ZONA.fullmatch(_plano(renglon)))
    return aviso, [z["ml"] for t in ts for z in t["zocalos"]], s["ambiguedades"]


_L = "Zocalo: h = 7 cm en fondo (2.40) y lateral izquierdo (1.80)"


def test_el_zocalo_que_el_plano_no_dice_no_se_pone():
    # El caso de producción: el lector dibujó además uno de 0.60 que no está escrito.
    aviso, quedan, notas = _zocalos(_L, (2.4, [(2.4, 0.07), (0.6, 0.07)]), (1.2, [(1.8, 0.07)]))
    assert aviso is None and quedan == [2.4, 1.8]
    assert len(notas) == 2 and not any("0.60" in n for n in notas)


def test_si_falta_uno_en_una_l_no_se_saca_nada():
    aviso, quedan, notas = _zocalos(_L, (2.4, [(2.4, 0.07), (0.6, 0.07)]), (1.2, []))
    assert aviso and quedan == [2.4, 0.6] and len(notas) == 2


def test_un_sobrante_con_otro_alto_no_se_saca():
    aviso, quedan, _ = _zocalos("Zocalo: h = 7 cm en fondo (1.80)", (1.8, [(1.8, 0.07), (0.6, 0.10)]))
    assert aviso and quedan == [1.8, 0.6]


def test_en_una_pieza_sola_quedan_exactamente_los_escritos():
    aviso, quedan, _ = _zocalos("Zocalo: h = 7 cm en fondo (1.80)", (1.8, [(2.0, 0.07), (0.6, 0.07)]))
    assert aviso is None and quedan == [1.8]


def test_una_alzada_no_impide_agregar_el_zocalo_escrito_que_falta():
    t = {"id": "t0", "descripcion": "T0", "largo_m": {"valor": 2.4}, "ancho_m": {"valor": 0.6},
         "zocalos": [{"tipo": "zocalo", "lado": "trasero", "ml": 2.4, "alto_m": 0.07, "status": "UNANCHORED"},
                     {"tipo": "alzada", "lado": "trasero", "ml": 2.4, "alto_m": 0.6}]}
    bd = {"dual_read_result": {"sectores": [{"id": "s", "tramos": [t]}]}}
    renglon = "Zocalo: h = 7 cm en fondo (2.40) y lateral izquierdo (0.60)"
    assert _completar_zocalos(bd, ["s"], _ZOCALO_ZONA.fullmatch(_plano(renglon))) is None
    assert [z["ml"] for z in t["zocalos"] if z["tipo"] == "zocalo"] == [2.4, 0.6]
