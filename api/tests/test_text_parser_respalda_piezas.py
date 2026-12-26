"""El parser de texto no deja pasar una medida que el texto no dice (blindaje de la CLASE).

Caso real de Javi (15/12): #810 evitó llamar al modelo si el texto no trae ninguna medida. No alcanza: pasan la regex
(«vanitory con zócalo de 10 cm», «bacha Johnson 52x37», «mesada 2,60 x 0,60 y vanitory en el mismo») y el modelo igual
inventa un vanitory 0,60 × 0,50. `respaldar_piezas` deja solo lo que el texto respalda. El modelo va con un doble
«como producción»: contesta SIEMPRE algo, diga lo que diga el texto."""
import re

import pytest

from app.modules.quote_engine import text_parser as tp
from app.modules.quote_engine.brief_measures import brief_measures_m
from app.modules.quote_engine.text_parser import parse_brief_to_card, respaldar_piezas, texto_trae_medidas

VANITORY = {"description": "Vanitory", "largo": 0.6, "prof": 0.5}
ZOCALO_VANITORY = {"description": "Vanitory zócalo atrás", "largo": 0.6, "alto": 0.07}


def _modelo(*piezas):
    async def _m(notes, material, project=""):
        return {"pieces": [dict(p) for p in piezas]}
    return _m


def _tramos(card):
    return [t for s in card["sectores"] for t in s["tramos"]]


# ── lo que el modelo inventa y el texto no dice ──

@pytest.mark.parametrize("texto", [
    "vanitory con zócalo de 10 cm",
    "vanitory en mármol, bacha Johnson 52x37",
    "vanitory con bacha Johnson de 40 cm",
])
async def test_un_vanitory_inventado_no_pasa(monkeypatch, texto):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(VANITORY, ZOCALO_VANITORY))
    assert await parse_brief_to_card(texto, "Mármol") is None


async def test_bacha_52x37_no_es_una_mesada(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo({"description": "Mesada", "largo": 0.52, "prof": 0.37}))
    assert await parse_brief_to_card("vanitory con bacha Johnson 52x37", "Mármol") is None


async def test_seccion_con_algunas_medidas_y_una_pieza_sin(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(
        {"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}, VANITORY, ZOCALO_VANITORY))
    card = await parse_brief_to_card("mesada 2,60 x 0,60 y vanitory en el mismo", "Silestone")
    (t,) = _tramos(card)
    assert t["descripcion"] == "Mesada cocina" and t["zocalos"] == []           # ni el vanitory ni su zócalo
    assert card["sin_medida"] == ["Vanitory"]
    bano = next(s for s in card["sectores"] if s["tipo"] == "bano")
    assert bano["tramos"] == [] and bano["piezas_sin_medida"] == ["Vanitory"]   # el ambiente la pide como «falta la medida»


async def test_un_par_del_texto_lo_usa_una_sola_pieza(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(
        {"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}, {"description": "Mesada fantasma", "largo": 2.6, "prof": 0.6}))
    card = await parse_brief_to_card("mesada 2,60 x 0,60", "Silestone")
    assert [t["descripcion"] for t in _tramos(card)] == ["Mesada cocina"]


# ── las medidas reales siguen pasando ──

@pytest.mark.parametrize("texto", [
    "mesada 2,60 x 0,60", "mesada 2.60×0.60", "mesada 260 x 60 cm", "mesada de 2,60 por 0,60",
    "mesada de 2,60 y 0,60 de fondo", "mesada de 2,60 de largo y 0,60 de profundidad",
])
async def test_las_medidas_reales_pasan_confirmadas(monkeypatch, texto):
    monkeypatch.setattr(tp, "parse_measurements", _modelo({"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}))
    assert texto_trae_medidas(texto)
    (t,) = _tramos(await parse_brief_to_card(texto, "Silestone"))
    assert (t["largo_m"]["valor"], t["ancho_m"]["valor"], t["ancho_m"]["status"]) == (2.6, 0.6, "CONFIRMADO")


async def test_dos_metros_sesenta_trae_el_largo_y_la_profundidad_la_pone_el_codigo(monkeypatch):
    # el modelo dice 0,50 de profundidad: no la dijo el texto, así que no vale; la pone la config y queda sin confirmar
    monkeypatch.setattr(tp, "parse_measurements", _modelo({"description": "Mesada cocina", "largo": 2.6, "prof": 0.5}))
    assert texto_trae_medidas("mesada de dos metros sesenta")
    (t,) = _tramos(await parse_brief_to_card("mesada de dos metros sesenta", "Silestone"))
    assert t["largo_m"]["status"] == "CONFIRMADO" and t["largo_m"]["valor"] == 2.6
    assert t["ancho_m"]["valor"] == 0.6 and t["ancho_m"]["status"] != "CONFIRMADO"
    assert "profundidad" in t["ancho_m"]["unanchored_reason"]


async def test_largo_suelto_con_la_profundidad_escrita_aparte_queda_confirmada(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo({"description": "Mesada cocina", "largo": 2.0, "prof": 0.65}))
    (t,) = _tramos(await parse_brief_to_card("mesada de 2 m, fondo 65 cm", "Silestone"))
    assert (t["largo_m"]["valor"], t["ancho_m"]["valor"], t["ancho_m"]["status"]) == (2.0, 0.65, "CONFIRMADO")


async def test_el_zocalo_del_texto_pasa_y_el_alto_inventado_se_reemplaza_por_el_de_la_config(monkeypatch):
    texto = "mesada 2,60 x 0,60 con zócalo de 10 cm"
    monkeypatch.setattr(tp, "parse_measurements", _modelo(
        {"description": "Mesada", "largo": 2.6, "prof": 0.6}, {"description": "Zócalo atrás", "largo": 2.6, "alto": 0.1}))
    (z,) = _tramos(await parse_brief_to_card(texto, "Silestone"))[0]["zocalos"]
    assert z["alto_m"] == 0.1 and "alto_por_defecto" not in z
    monkeypatch.setattr(tp, "parse_measurements", _modelo(
        {"description": "Mesada", "largo": 2.6, "prof": 0.6}, {"description": "Zócalo atrás", "largo": 2.6, "alto": 0.08}))
    (z,) = _tramos(await parse_brief_to_card("mesada 2,60 x 0,60 con zócalo", "Silestone"))[0]["zocalos"]
    assert z["alto_m"] == 0.05 and z["alto_por_defecto"] is True      # el 0,08 era del modelo, no del texto


# ── medidas del texto (brief_measures) ──

@pytest.mark.parametrize("texto,esperado", [
    ("mesada 2,60 y 0,60 de fondo", [2.6, 0.6]),
    ("dos metros sesenta", [2.6]),
    ("un metro veinte y cinco", [1.25]),
    ("tres metros", [3.0]),
    ("mesada 2,6 por 0,6", [2.6, 0.6]),
    ("regrueso 6,50 ml", [6.5]),
    ("llamame al 341 6922973, plazo 3 semanas, 2 mesadas", []),
])
def test_medidas_del_texto(texto, esperado):
    assert brief_measures_m(texto) == esperado


def test_el_gate_usa_las_mismas_reglas():
    assert texto_trae_medidas("vanitory en dos opciones de marmol barato") is False
    assert texto_trae_medidas("mesada 2,60 y 0,60 de fondo") is True


def test_respaldar_no_toca_el_original_ni_inventa_sin_medidas():
    parsed = {"pieces": [dict(VANITORY)]}
    out = respaldar_piezas(parsed, "vanitory en dos opciones")
    assert out["pieces"] == [] and out["sin_medida"] == ["Vanitory"] and parsed == {"pieces": [VANITORY]}


def test_el_prompt_ya_no_ensena_la_profundidad_por_defecto_como_ejemplo():
    assert not re.search(r'"prof": 0\.6\b', tp.PARSE_SYSTEM)


# ── el brief real, de punta a punta ──

async def test_el_brief_real_con_un_modelo_que_siempre_contesta_pide_la_medida_del_vanitory(client, db_session, monkeypatch):
    from sqlalchemy import select

    from app.models.quote import Quote
    from app.modules.quote_engine import brief_splitter as bs
    from tests.test_pedido_borde_materializa import BRIEF, _armar_pedido

    await _armar_pedido(db_session, monkeypatch)      # el modelo (doble) contesta un vanitory 0,6 × 0,5 si el texto no trae medidas
    monkeypatch.setattr(tp, "parse_measurements", _modelo(VANITORY, ZOCALO_VANITORY))   # y también: Vanitory + zócalo para CUALQUIER texto
    sp = bs.alternativas_por_linea(BRIEF)
    for i in (2, 3):
        assert await tp.parse_brief_to_card(sp.section_text(i), sp.secciones[i].material, "") is None   # el baño no trae medidas
    banos = [q for q in (await db_session.execute(select(Quote))).scalars() if q.quote_breakdown["ambiente"]["clave"] == "bano"]
    assert len(banos) == 2
    for q in banos:
        (sec,) = q.quote_breakdown["dual_read_result"]["sectores"]
        assert sec["tramos"] == [] and sec["piezas_sin_medida"] == ["Vanitory"]
    r = await client.post("/api/quotes/A/pedido/confirmar", json={"ambientes": [
        {"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "No lleva"}},
        {"clave": "isla", "respuestas": {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}},
        {"clave": "bano", "respuestas": {"pileta": "De apoyo", "zocalo": "Sí, 7 cm"}}]})
    assert r.status_code == 422, r.text
    codes = {(f["letra"], f["code"]) for f in r.json()["detail"]["faltantes"]}
    assert ("C", "falta_medida") in codes and ("D", "falta_medida") in codes
