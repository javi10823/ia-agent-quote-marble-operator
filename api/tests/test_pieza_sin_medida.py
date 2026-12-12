"""Una pieza nombrada sin medida no tira abajo el pedido: se avisa y el resto se lee."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.quote_engine import text_parser as tp


def _resp(obj):
    r = MagicMock()
    r.content = [MagicMock(text=json.dumps(obj))]
    r.stop_reason = "end_turn"
    return r


def _parse(pieces):
    client = MagicMock()
    client.messages.create = AsyncMock(return_value=_resp({"pieces": pieces, "pileta": None, "anafe": False}))
    with patch("anthropic.AsyncAnthropic", return_value=client):
        import asyncio
        return asyncio.run(tp.parse_measurements("cocina 3,2 x 0,62 y el baño después te paso", "Silestone Blanco Norte"))


def test_la_pieza_sin_medida_se_saca_y_se_avisa_el_resto_se_lee():
    parsed = _parse([{"description": "Mesada cocina", "largo": 3.2, "prof": 0.62, "quantity": 1},
                     {"description": "Mesada baño", "largo": None, "prof": 0.6, "quantity": 1}])
    assert parsed and [p["description"] for p in parsed["pieces"]] == ["Mesada cocina"]
    assert parsed["sin_medida"] == ["Mesada baño"]
    card = tp.parsed_pieces_to_card(parsed, "Silestone Blanco Norte")
    assert card["sin_medida"] == ["Mesada baño"] and "Mesada baño" in card["m2_warning"]


def test_si_ninguna_pieza_tiene_medida_no_hay_lectura():
    assert _parse([{"description": "Mesada baño", "largo": None, "quantity": 1}]) is None


def test_el_supuesto_del_paso_2_nombra_la_pieza_sin_medida():
    from app.modules.quote_engine.context_analyzer import _build_assumptions

    res = _build_assumptions({}, None, {"sectores": [], "sin_medida": ["Mesada baño"]}, {})
    fila = next(a for a in res if a["field"] == "Piezas sin medida")
    assert fila["value"] == "Mesada baño"
    assert not [a for a in _build_assumptions({}, None, {"sectores": []}, {}) if a["field"] == "Piezas sin medida"]
