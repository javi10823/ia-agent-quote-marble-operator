"""CAPA 2b — GROUNDING contra la fuente, camino PLANO (código real; lectura del modelo SIMULADA a mano).

Punto de inyección: el dict `dual_read_result` que devolvería el lector de planos (dual_reader / multi_crop_reader).
Corre de verdad: plan_anchor_validator.annotate_anchoring (el mismo que llama agent.py:644) y piece_review.
Las "cotas del plano" (capa de texto del PDF) son sintéticas. NO se prueba aquí la visión real del modelo (eso exige
llamadas pagas: ver sección de limitaciones del informe).
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from app.modules.quote_engine.piece_review import tramo_review_reason
from app.modules.quote_engine.plan_anchor_validator import annotate_anchoring

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa2b_plano.json"
_res: dict[str, dict] = {}


@pytest.fixture(scope="module", autouse=True)
def _guardar():
    yield
    SALIDA.write_text(json.dumps(_res, ensure_ascii=False, indent=1, default=str))


def lectura(largo, ancho=0.60, conf=0.95, status="CONFIRMADO"):
    f = lambda v: {"valor": v, "status": status, "confidence": conf}  # noqa: E731
    return {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": [
        {"id": "t1", "descripcion": "Mesada cocina", "largo_m": f(largo), "ancho_m": f(ancho), "m2": {"valor": round(largo * ancho, 2)},
         "zocalos": [], "frentin": [], "regrueso": []}]}]}


def anclar(nombre, dual, cotas):
    r = annotate_anchoring(copy.deepcopy(dual), cotas)
    t = r["sectores"][0]["tramos"][0]
    _res[nombre] = {"cotas_de_referencia": cotas, "largo_valor": t["largo_m"]["valor"], "largo_status": t["largo_m"]["status"],
                    "ancho_status": t["ancho_m"]["status"], "requires_human_review": r.get("requires_human_review", False),
                    "razon_de_revision": tramo_review_reason(t)}
    return r, t


COTAS_PLANO = [2.40, 0.60]  # el plano sintético tiene escritas estas dos cotas


def test_control():
    r, t = anclar("CONTROL", lectura(2.40), COTAS_PLANO)
    assert t["largo_m"]["status"] == "CONFIRMADO" and not r.get("requires_human_review")


def test_C_24m_queda_UNANCHORED_pero_el_valor_se_conserva():
    r, t = anclar("C_24m_plano", lectura(24.0), COTAS_PLANO)
    assert t["largo_m"]["status"] == "UNANCHORED" and r["requires_human_review"] is True
    assert t["largo_m"]["valor"] == 24.0, "el valor NO se descarta: solo se marca"


def test_D_220_queda_UNANCHORED():
    _, t = anclar("D_2.20_plano", lectura(2.20), COTAS_PLANO)
    assert t["largo_m"]["status"] == "UNANCHORED"


def test_A_medida_inventada_1_75_queda_UNANCHORED():
    _, t = anclar("A_1.75_inventada_plano", lectura(2.40, 1.75), COTAS_PLANO)
    assert t["ancho_m"]["status"] == "UNANCHORED" and t["largo_m"]["status"] == "CONFIRMADO"


def test_E_cm_como_m_240_queda_UNANCHORED():
    _, t = anclar("E_240_como_metros_plano", lectura(240.0, 60.0), COTAS_PLANO)
    assert t["largo_m"]["status"] == "UNANCHORED"


def test_F_plano_dice_2_40_brief_dice_2_20_ambos_anclan_y_nadie_ve_la_contradiccion():
    """agent.py:632-634 une cotas del plano + medidas del brief: cualquiera de las dos respalda."""
    referencias = COTAS_PLANO + [2.20, 0.60]
    _, t_a = anclar("F_modelo_elige_2.20_del_brief", lectura(2.20), referencias)
    _, t_b = anclar("F_modelo_elige_2.40_del_plano", lectura(2.40), referencias)
    assert t_a["largo_m"]["status"] == "CONFIRMADO" and t_b["largo_m"]["status"] == "CONFIRMADO"


def test_G_plano_escaneado_sin_cotas_el_grounding_es_no_op():
    """Foto/PDF escaneado: sin texto → `annotate_anchoring` no hace nada. 24 m queda CONFIRMADO."""
    r, t = anclar("G_escaneado_sin_cotas_24m", lectura(24.0), [])
    assert t["largo_m"]["status"] == "CONFIRMADO" and not r.get("requires_human_review")


def test_G_circularidad_las_cotas_transcriptas_por_el_mismo_modelo():
    """En escaneados la referencia son las cotas que TRANSCRIBIÓ el modelo (agent.py:541,634). Si transcribe 24,0, ancla."""
    _, t = anclar("G_circular_transcripcion_24", lectura(24.0), [24.0, 0.60])
    assert t["largo_m"]["status"] == "CONFIRMADO"


def test_G_confianza_baja_es_informativa():
    r, t = anclar("G_confianza_0.3_dudoso", lectura(2.40, conf=0.3, status="DUDOSO"), COTAS_PLANO)
    assert t["largo_m"]["status"] == "DUDOSO"  # el status DUDOSO sobrevive; el anclaje no lo toca
    assert _res["G_confianza_0.3_dudoso"]["razon_de_revision"], "se muestra 'verificar' (REVISAR), no bloquea (ver capa 3b)"
