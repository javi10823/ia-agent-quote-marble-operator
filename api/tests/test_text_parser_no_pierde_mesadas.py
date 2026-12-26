"""`respaldar_piezas` no hace desaparecer una mesada que el texto sí mide (QA Opus, crítico 2).

Invariante: cada pieza del texto queda como tramo o como «falta la medida» (que bloquea); nunca se pierde en silencio.
El modelo va con un doble de salida fija."""
import pytest

from app.modules.quote_engine import text_parser as tp
from app.modules.quote_engine.brief_measures import brief_medidas
from app.modules.quote_engine.text_parser import parse_brief_to_card, respaldar_piezas


def _modelo(*piezas):
    async def _m(notes, material, project=""):
        return {"pieces": [dict(p) for p in piezas]}
    return _m


def _p(desc, largo, prof=0.6, **kw):
    return {"description": desc, "largo": largo, "prof": prof, **kw}


def _tramos(card):
    return [(t["descripcion"], t["largo_m"]["valor"], t["ancho_m"]["valor"]) for s in card["sectores"] for t in s["tramos"]]


# (a) la palabra del recorte solo vale si va pegada a la medida y la medida es de recorte
async def test_mesada_con_bacha_y_otra_mesada_quedan_las_dos(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(_p("Mesada 1", 2.4), _p("Mesada 2", 1.8)))
    card = await parse_brief_to_card("Cocina: mesada con bacha 2,40 x 0,60, otra mesada 1,80 x 0,60", "Silestone")
    assert _tramos(card) == [("Mesada 1", 2.4, 0.6), ("Mesada 2", 1.8, 0.6)]
    assert not card["sin_medida"]


async def test_la_isla_despues_de_una_pileta_no_se_pierde(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(_p("Mesada cocina", 2.4, ambiente="cocina"), _p("Isla", 1.8, 0.9, ambiente="isla")))
    card = await parse_brief_to_card("Mesada 2,40 x 0,60 con pileta empotrada. Isla 1,80 x 0,90", "Silestone")
    assert [t[0] for t in _tramos(card)] == ["Mesada cocina", "Isla"]


@pytest.mark.parametrize("texto", ["vanitory con bacha Johnson 52x37", "mesada con anafe 60 cm", "bacha de 52 x 37"])
def test_los_recortes_pegados_a_la_palabra_siguen_excluidos(texto):
    assert brief_medidas(texto, ("bacha", "pileta", "johnson", "anafe")) == ([], [])


# (b) la unidad no se propaga a un lado que ya tiene sentido en metros
async def test_cocina_en_l_con_un_lado_en_metros_y_otro_en_cm(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(_p("Tramo 1", 2.4), _p("Tramo 2", 1.8)))
    card = await parse_brief_to_card("Cocina en L: 2,40 x 60 cm y 1,80 x 60 cm", "Silestone")
    assert _tramos(card) == [("Tramo 1", 2.4, 0.6), ("Tramo 2", 1.8, 0.6)]


@pytest.mark.parametrize("texto,par", [("2,60 x 60 cm", (2.6, 0.6)), ("240x60 cm", (2.4, 0.6)), ("260 x 60 cm", (2.6, 0.6)), ("2,60 x 0,60 m", (2.6, 0.6))])
def test_unidad_del_par(texto, par):
    assert brief_medidas(texto)[0] == [par]


# (c) dos mesadas iguales: el texto dice «2 mesadas de …»
async def test_dos_mesadas_iguales_las_respalda_el_mismo_par(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(_p("Mesada A", 2.0), _p("Mesada B", 2.0)))
    card = await parse_brief_to_card("2 mesadas de 2,00 x 0,60", "Silestone")
    assert [t[0] for t in _tramos(card)] == ["Mesada A", "Mesada B"] and not card["sin_medida"]


async def test_dos_piezas_con_un_solo_par_y_sin_cantidad_la_segunda_pide_medida(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(_p("Mesada A", 2.0), _p("Mesada B", 2.0)))
    card = await parse_brief_to_card("mesada 2,00 x 0,60", "Silestone")
    assert [t[0] for t in _tramos(card)] == ["Mesada A"] and card["sin_medida"] == ["Mesada B"]


# (d) una pieza descartada sin ambiente en el nombre igual pide su medida
@pytest.mark.parametrize("nombre", ["Mesada", "Mesada tramo 1"])
async def test_la_pieza_descartada_sin_ambiente_va_al_primer_sector(monkeypatch, nombre):
    monkeypatch.setattr(tp, "parse_measurements", _modelo(_p("Mesada cocina", 2.6), _p(nombre, 1.1, 0.4)))
    card = await parse_brief_to_card("mesada cocina 2,60 x 0,60 y otra mesada", "Silestone")
    assert [t[0] for t in _tramos(card)] == ["Mesada cocina"]
    assert [x for s in card["sectores"] for x in s.get("piezas_sin_medida", [])] == [nombre]


def test_respaldar_sigue_reportando_la_descartada():
    out = respaldar_piezas({"pieces": [_p("Mesada", 1.1, 0.4)]}, "mesada 2,60 x 0,60")
    assert out["pieces"] == [] and out["sin_medida"] == ["Mesada"]
