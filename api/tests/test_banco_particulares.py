"""Banco de los 6 pedidos reales de clientes particulares (G01–G06). Sin modelo: corre en cada cambio.

Si algo de cómo se lee un pedido vuelve a romperse (cliente, chips, opciones «X o Y», ambiente con otro
material), este banco lo atrapa antes de que lo vea el operador."""
import json
from pathlib import Path

import pytest

from app.modules.agent.agent import _extract_quote_info
from app.modules.quote_engine import brief_splitter as bs

BRIEFS = json.loads((Path(__file__).parent / "fixtures_briefs_particulares.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("caso,cliente", [
    ("G01", None), ("G02", "Romina Scaglia"), ("G03", "Gustavo Peralta Ramos"),
    ("G04", None), ("G05", "Arq. Rafael Araya"), ("G06", "Arq. Nadia"),
])
def test_el_cliente_sale_de_los_chips_o_queda_vacio(caso, cliente):
    info = _extract_quote_info(BRIEFS[caso])
    assert (info.get("client_name") or None) == cliente, info


@pytest.mark.parametrize("caso", sorted(BRIEFS))
def test_la_linea_de_chips_siempre_se_reconoce(caso):
    assert bs.chip_line_indexes(bs.number_lines(BRIEFS[caso])) == [0]


def test_g02_dos_opciones_de_material():
    sp = bs.alternativas_split(BRIEFS["G02"])
    assert sp and len(sp.secciones) == 2 and all(s.alternativa for s in sp.secciones)


def test_g06_dos_opciones_de_cocina_y_un_ambiente_aparte():
    sp = bs.alternativas_split(BRIEFS["G06"])
    assert sp and [s.alternativa for s in sp.secciones] == [True, True, False]
    assert sp.secciones[2].nombre == "Baños"
