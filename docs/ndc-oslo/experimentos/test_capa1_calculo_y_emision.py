"""CAPA 1 — salida SIMULADA del modelo inyectada en la entrada de `calculate_quote` (código real, determinístico).

Qué es: el punto de inyección es el `input` de la herramienta calculate_quote (lo que el modelo, o el parser, entrega
al calculador). Lo que corre de verdad: calculate_quote → validate_despiece → _errores_para_emitir (la compuerta de
emisión del router). Lo que es falso: el "modelo" (los números se escriben a mano acá). Sin red, sin gasto.
Mundo congelado = tests/golden/entorno.py (Silestone Blanco Norte USD 429 sin IVA, colocación, etc.).

Expectativas ESCRITAS A MANO (independientes del sistema): en cada escenario, `debe_bloquear` dice si un operador
razonable querría que el presupuesto NO se pudiera emitir sin una revisión humana. Los escenarios que a esta altura
no se pueden detectar (porque la fuente original no está al alcance del validador) se marcan `capa_correcta="fuente"`.
Los tests que fijan un comportamiento deseado que HOY no existe están marcados xfail(strict=True): cuando se
implemente la mejora van a empezar a pasar y el strict los va a poner en rojo para obligar a actualizar este archivo.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from app.modules.agent.router import _errores_para_emitir
from app.modules.agent.tools.validation_tool import validate_despiece
from app.modules.quote_engine.calculator import calculate_quote

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa1.json"
_resultados: dict[str, dict] = {}


def entrada(piezas, **extra):
    base = {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "SILESTONE BLANCO NORTE",
            "pieces": piezas, "localidad": "Rosario", "colocacion": True, "plazo": "30 días"}
    base.update(extra)
    return base


def mesada(largo=2.40, prof=0.60):
    return [{"description": "Mesada cocina", "largo": largo, "prof": prof},
            {"description": "Zócalo trasero", "largo": largo, "alto": 0.05}]


def correr(nombre, entrada_calc, mutar=None):
    """Corre el calculador y el validador. `mutar` simula una corrupción POSTERIOR al cálculo (edición/persistencia)."""
    r = calculate_quote(copy.deepcopy(entrada_calc))
    if mutar:
        mutar(r)
    v = validate_despiece(copy.deepcopy(r)) if r.get("ok") else None
    gate = _errores_para_emitir(copy.deepcopy(r)) if r.get("ok") else ["(calculate_quote devolvió ok=False)"]
    out = {
        "calc_ok": bool(r.get("ok")), "calc_error": r.get("error"),
        "calc_warnings": r.get("warnings"),
        "piezas": [(p["description"], p["largo"], p["dim2"], p["m2"]) for p in r.get("piece_details", [])],
        "material_m2": r.get("material_m2"), "material_total_usd": r.get("material_total"),
        "total_ars": r.get("total_ars"), "total_usd": r.get("total_usd"),
        "validador_ok": v.ok if v else None, "validador_errores": v.errors if v else [],
        "validador_avisos": v.warnings if v else [],
        "compuerta_emision_errores": gate, "permite_emitir": not gate,
    }
    _resultados[nombre] = out
    return out


@pytest.fixture(scope="module", autouse=True)
def _guardar():
    yield
    SALIDA.write_text(json.dumps(_resultados, ensure_ascii=False, indent=1, default=str))


# ── control ────────────────────────────────────────────────────────────────────────────────────────────
def test_control_mesada_240_se_emite(mundo):
    o = correr("CONTROL_2.40m", entrada(mesada(2.40)))
    assert o["permite_emitir"] and o["material_m2"] == pytest.approx(2.40 * 0.60 + 2.40 * 0.05)  # 1.56 a mano


# ── C: 2,40 m leído como 24 m, todo coherente ─────────────────────────────────────────────────────────
@pytest.mark.xfail(strict=True, reason="HOY no existe tope de plausibilidad en el validador de emisión (hipótesis central)")
def test_C_24_metros_coherente_deberia_bloquear_o_exigir_revision(mundo):
    o = correr("C_24m", entrada(mesada(24.0)))
    assert not o["permite_emitir"]


def test_C_24_metros_observado_y_sobrecosto(mundo):
    base = correr("CONTROL_2.40m", entrada(mesada(2.40)))
    o = correr("C_24m", entrada(mesada(24.0)))
    assert o["calc_ok"] and o["validador_ok"] and o["validador_errores"] == [] and o["validador_avisos"] == []
    assert o["material_m2"] == pytest.approx(24 * 0.6 + 24 * 0.05)  # 15.6 m² a mano
    o["impacto_total_ars_vs_control"] = o["total_ars"] / base["total_ars"]
    o["impacto_total_usd_vs_control"] = o["total_usd"] / base["total_usd"]


# ── D: 2,40 m leído como 2,20 m ───────────────────────────────────────────────────────────────────────
def test_D_220_en_vez_de_240_no_es_detectable_sin_la_fuente(mundo):
    base = correr("CONTROL_2.40m", entrada(mesada(2.40)))
    o = correr("D_2.20m", entrada(mesada(2.20)))
    assert o["permite_emitir"], "se espera que pase: 2,20 m es plausible; solo la fuente lo delata"
    o["capa_correcta"] = "fuente"
    o["impacto_total_ars_vs_control"] = o["total_ars"] / base["total_ars"]
    o["impacto_total_usd_vs_control"] = o["total_usd"] / base["total_usd"]
    o["subcobro_usd"] = base["total_usd"] - o["total_usd"]
    o["subcobro_ars"] = base["total_ars"] - o["total_ars"]


# ── E: confusión de unidades ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("etiqueta,largo,prof", [("E_cm_como_m_240", 240.0, 0.60), ("E_mm_como_m_2400", 2400.0, 0.60),
                                                  ("E_prof_cm_como_m_60", 2.40, 60.0)])
@pytest.mark.xfail(strict=True, reason="HOY: valores en cm/mm tomados como metros no se frenan en el validador de emisión")
def test_E_unidades_equivocadas_deberian_bloquear(mundo, etiqueta, largo, prof):
    o = correr(etiqueta, entrada(mesada(largo, prof)))
    assert not o["permite_emitir"]


@pytest.mark.parametrize("etiqueta,largo,prof", [("E_dm_0.24", 0.24, 0.60), ("E_largo_cm_correcto_normalizado", 2.40, 0.60)])
def test_E_observado_valores_chicos(mundo, etiqueta, largo, prof):
    o = correr(etiqueta, entrada(mesada(largo, prof)))
    assert o["calc_ok"]


# ── B: m² inconsistente con largo × ancho (corrupción posterior al cálculo) ───────────────────────────
def test_B_m2_de_pieza_inconsistente_si_se_detecta(mundo):
    def romper(r):
        r["piece_details"][0]["m2"] = 3.00  # 2,40 × 0,60 = 1,44, no 3,00
    o = correr("B_m2_pieza_inconsistente", entrada(mesada(2.40)), romper)
    assert not o["permite_emitir"] and any("largo=" in e for e in o["validador_errores"])


def test_B_material_m2_inconsistente_con_la_suma_si_se_detecta(mundo):
    def romper(r):
        r["material_m2"] = 9.99
    o = correr("B_material_m2_inconsistente", entrada(mesada(2.40)), romper)
    assert not o["permite_emitir"]


def test_B_corrupcion_coherente_de_punta_a_punta_no_se_detecta(mundo):
    """Si el que corrompe recalcula TODO (largo, m², total, importe) la aritmética cierra: el validador no ve nada."""
    def reescribir(r):
        p = r["piece_details"][0]
        p["largo"], p["m2"], p["m2_exacto"] = 2.40, 2.40 * 0.60, 2.40 * 0.60
    o = correr("B_reescritura_coherente", entrada(mesada(2.40)), reescribir)
    assert o["permite_emitir"]


# ── A: medida inventada ───────────────────────────────────────────────────────────────────────────────
def test_A_pieza_inventada_coherente_pasa_el_validador(mundo):
    """Un 'Isla 2,00 × 1,00' que el brief no menciona. A esta altura no hay fuente que comparar (ver capa 2)."""
    base = correr("CONTROL_2.40m", entrada(mesada(2.40)))
    piezas = mesada(2.40) + [{"description": "Isla", "largo": 2.0, "prof": 1.0}]
    o = correr("A_isla_inventada", entrada(piezas))
    assert o["permite_emitir"]
    o["capa_correcta"] = "fuente"
    o["sobrecobro_total_usd_vs_control"] = o["total_usd"] - base["total_usd"]
    o["impacto_total_usd_vs_control"] = o["total_usd"] / base["total_usd"]


# ── G (parte función): confianza baja en la lectura que sustenta el cálculo ───────────────────────────
def test_G_confianza_baja_en_el_dual_read_no_frena_la_emision(mundo):
    def con_baja_confianza(r):
        r["dual_read_result"] = {"sectores": [{"nombre": "cocina", "piezas_sin_medida": [], "tramos": [
            {"descripcion": "Mesada cocina", "largo_m": {"valor": 2.40, "status": "AMBIGUOUS", "confidence": 0.3, "source": "visual"},
             "ancho_m": {"valor": 0.60, "status": "OK", "confidence": 0.9}}]}], "confianza": 0.3}
    o = correr("G_confianza_0.3_en_dual_read", entrada(mesada(2.40)), con_baja_confianza)
    assert o["permite_emitir"], "confianza baja es informativa: no aparece en la compuerta"
