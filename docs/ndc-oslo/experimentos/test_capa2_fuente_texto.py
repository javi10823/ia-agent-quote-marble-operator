"""CAPA 2a — GROUNDING contra la fuente, camino TEXTO (código real; respuesta del modelo SIMULADA a mano).

Punto de inyección: la salida del lector de texto (`text_parser._parse_measurements_una_vez`), es decir el dict
{"pieces": [...]} que el modelo devolvería. Lo que corre de verdad: `respaldar_piezas(parsed, brief)` (función pura,
text_parser.py:129) y `brief_medidas` (brief_measures.py). No hay red ni modelo: es la capa determinística que decide
si una pieza que "dijo el modelo" está respaldada por el texto del operador.

Brief 100% sintético ("Cliente Prueba"). Expectativas escritas a mano.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from app.modules.quote_engine.brief_measures import brief_medidas
from app.modules.quote_engine.text_parser import respaldar_piezas

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa2a_texto.json"
_res: dict[str, dict] = {}


@pytest.fixture(scope="module", autouse=True)
def _guardar():
    yield
    SALIDA.write_text(json.dumps(_res, ensure_ascii=False, indent=1, default=str))


def modelo_dice(*piezas):
    return {"pieces": [dict(p) for p in piezas]}


def correr(nombre, brief, parsed):
    out = respaldar_piezas(parsed, brief)
    pares, sueltas = brief_medidas(brief)
    _res[nombre] = {"brief": brief, "medidas_del_brief_m": {"pares": pares, "sueltas": sueltas},
                    "el_modelo_dijo": [(p.get("description"), p.get("largo"), p.get("prof"), p.get("alto")) for p in parsed["pieces"]],
                    "quedan": [(p.get("description"), p.get("largo"), p.get("prof"), p.get("alto"), p.get("prof_por_defecto")) for p in out["pieces"]],
                    "descartadas": out.get("_sin_respaldo", [])}
    return out


BRIEF = "Cliente Prueba, cocina 2,40 x 0,60 en silestone blanco norte"


def test_control_el_modelo_lee_bien(mundo=None):
    o = correr("CONTROL", BRIEF, modelo_dice({"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}))
    assert [(p["largo"], p["prof"]) for p in o["pieces"]] == [(2.40, 0.60)]


def test_A_pieza_inventada_se_descarta():
    o = correr("A_isla_inventada", BRIEF, modelo_dice(
        {"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}, {"description": "Isla", "largo": 2.0, "prof": 1.0}))
    assert [p["description"] for p in o["pieces"]] == ["Mesada cocina"] and o["_sin_respaldo"] == ["Isla"]


def test_C_24_metros_por_2_40_se_descarta_en_camino_texto():
    o = correr("C_24m_texto", BRIEF, modelo_dice({"description": "Mesada cocina", "largo": 24.0, "prof": 0.60}))
    assert o["pieces"] == [] and o["_sin_respaldo"] == ["Mesada cocina"]


def test_D_220_por_240_se_descarta_en_camino_texto():
    o = correr("D_2.20m_texto", BRIEF, modelo_dice({"description": "Mesada cocina", "largo": 2.20, "prof": 0.60}))
    assert o["pieces"] == [] and o["_sin_respaldo"] == ["Mesada cocina"]


def test_D_borde_de_tolerancia_1cm():
    """La tolerancia es 1 cm (plan_anchor_validator.TOLERANCE). 2,39 pasa, 2,38 no."""
    ok = correr("D_2.39_dentro_tolerancia", BRIEF, modelo_dice({"description": "Mesada cocina", "largo": 2.39, "prof": 0.60}))
    no = correr("D_2.38_fuera_tolerancia", BRIEF, modelo_dice({"description": "Mesada cocina", "largo": 2.38, "prof": 0.60}))
    assert len(ok["pieces"]) == 1 and no["pieces"] == []


@pytest.mark.parametrize("nombre,brief,esperado_par", [
    ("E_brief_240x60_sin_unidad_se_toma_cm", "cocina 240 x 60", (2.4, 0.6)),
    ("E_brief_240x60cm", "cocina 240x60 cm", (2.4, 0.6)),
    ("E_brief_mm_se_ignora", "cocina 2400 x 600 mm", None),
    ("E_brief_24_sin_unidad_se_toma_como_cm_0.24", "cocina 24 x 0,60", (0.24, 0.6)),
    ("E_brief_2400_sin_unidad_se_descarta_por_MAX_M", "cocina 2400 x 60", None),
])
def test_E_unidades_en_el_brief(nombre, brief, esperado_par):
    pares, _ = brief_medidas(brief)
    _res[nombre] = {"brief": brief, "pares_m": pares}
    assert (pares[0] if pares else None) == esperado_par


def test_E_el_modelo_convierte_mal_pero_el_texto_manda():
    """Brief en cm; el modelo devuelve 240 (cm sin convertir) como metros: no coincide con 2,40 → se descarta."""
    o = correr("E_modelo_240_cm_como_m", "cocina 240 x 60", modelo_dice({"description": "Mesada cocina", "largo": 240.0, "prof": 60.0}))
    assert o["pieces"] == []


def test_F_brief_con_dos_medidas_contradictorias_ambas_quedan_respaldadas():
    """Texto contradictorio consigo mismo ("2,40 x 0,60 ... en realidad 2,20 x 0,60"): ambos pares están en el brief,
    el modelo elige uno y el respaldo lo acepta. NO hay detección de contradicción interna."""
    brief = "Cliente Prueba, mesada 2,40 x 0,60. Corrección del cliente: la mesada es 2,20 x 0,60"
    o = correr("F_texto_contradictorio", brief, modelo_dice({"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}))
    assert len(o["pieces"]) == 1
    pares, _ = brief_medidas(brief)
    assert (2.4, 0.6) in pares and (2.2, 0.6) in pares


def test_A2_el_modelo_inventa_la_profundidad_pero_el_texto_solo_trae_el_largo():
    """Brief con una medida suelta ('mesada de 2,40 m'): la profundidad que dice el modelo se REEMPLAZA por el default."""
    o = correr("A2_prof_inventada", "Cliente Prueba, mesada de 2,40 m en silestone blanco norte",
               modelo_dice({"description": "Mesada cocina", "largo": 2.40, "prof": 0.75}))
    p = o["pieces"][0]
    assert p["prof"] == 0.60 and p["prof_por_defecto"] is True


def test_A3_falso_positivo_la_medida_es_de_otra_cosa():
    """Un número del brief que NO es una mesada ('barra 2,40 x 0,60') respalda una mesada inventada con ese par."""
    o = correr("A3_par_de_otra_cosa", "Cliente Prueba, la barra de madera mide 2,40 x 0,60, cocina en silestone sin medidas todavía",
               modelo_dice({"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}))
    assert len(o["pieces"]) == 1  # respaldada por un par que pertenece a otro objeto → falso negativo del grounding
