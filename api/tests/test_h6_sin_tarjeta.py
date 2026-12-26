"""H6: si el texto trae medidas pero NINGUNA lectura del modelo las respalda, no se sigue «sin tarjeta».

Antes `parse_brief_to_card` devolvía None y el flujo caía al agente clásico, cuyo calculate_quote no se ancla a nada
(24 m, 2,20 en vez de 2,40 y 240 como metros se emitían). Esperado (escrito a mano): hay una tarjeta SIN tramos con la
pieza en «falta la medida» (el Paso 2 la pide y el validador frena la emisión), y nunca un importe con la medida del modelo."""
import pytest

from app.modules.quote_engine import text_parser as tp
from app.modules.quote_engine.text_parser import parse_brief_to_card

BRIEF = "Cliente Prueba, mesada 2,40 x 0,60 en silestone blanco norte"


def _modelo(piezas):
    async def _m(notes, material, project=""):
        return {"pieces": piezas}
    return _m


@pytest.mark.parametrize("largo,prof", [(24.0, 0.60), (2.20, 0.60), (240.0, 60.0), (2.40, 0.90)])
async def test_lectura_que_el_texto_no_respalda_deja_tarjeta_pidiendo_la_medida(monkeypatch, largo, prof):
    monkeypatch.setattr(tp, "parse_measurements", _modelo([{"description": "Mesada cocina", "largo": largo, "prof": prof}]))
    card = await parse_brief_to_card(BRIEF, "Silestone Blanco Norte")
    assert card is not None
    assert [t for s in card["sectores"] for t in s["tramos"]] == []          # ninguna medida del modelo llega al despiece
    assert card["sin_medida"] and any(s.get("piezas_sin_medida") for s in card["sectores"])


async def test_lectura_que_el_texto_respalda_sigue_igual(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo([{"description": "Mesada cocina", "largo": 2.40, "prof": 0.60}]))
    card = await parse_brief_to_card(BRIEF, "Silestone Blanco Norte")
    assert [(t["largo_m"]["valor"], t["ancho_m"]["valor"]) for s in card["sectores"] for t in s["tramos"]] == [(2.4, 0.6)]
    assert not card.get("sin_medida")


async def test_texto_sin_medidas_sigue_sin_tarjeta(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo([{"description": "Vanitory", "largo": 0.6, "prof": 0.5}]))
    assert await parse_brief_to_card("vanitory en dos opciones de mármol", "Mármol") is None


async def test_el_modelo_no_devuelve_nada_sigue_como_antes(monkeypatch):
    async def _vacio(*a, **k):
        return None
    monkeypatch.setattr(tp, "parse_measurements", _vacio)
    assert await parse_brief_to_card(BRIEF, "Silestone Blanco Norte") is None


@pytest.mark.parametrize("texto", ["vanitory con zócalo de 10 cm", "vanitory en mármol, bacha Johnson 52x37"])
async def test_texto_con_solo_zocalo_o_recorte_no_arma_tarjeta(monkeypatch, texto):
    """Sin medida de pieza en el texto (solo un alto de zócalo o un recorte) sigue sin tarjeta, como antes."""
    monkeypatch.setattr(tp, "parse_measurements", _modelo([{"description": "Vanitory", "largo": 0.6, "prof": 0.5}]))
    assert await parse_brief_to_card(texto, "Mármol") is None


async def test_largo_suelto_de_pieza_que_el_modelo_lee_distinto_pide_la_medida(monkeypatch):
    monkeypatch.setattr(tp, "parse_measurements", _modelo([{"description": "Mesada cocina", "largo": 24.0, "prof": 0.60}]))
    card = await parse_brief_to_card("Cliente Prueba, mesada de 2,40 m en silestone", "Silestone")
    assert card is not None and [t for s in card["sectores"] for t in s["tramos"]] == []
