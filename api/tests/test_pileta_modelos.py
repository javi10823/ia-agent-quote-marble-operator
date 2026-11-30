"""Varios modelos de pileta en un brief (Dux 7254 Dinale: 17 O340L + 2 E50/18 = 19 pegados)."""
import json
from pathlib import Path

import pytest

from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.pileta_modelos import extract_pileta_modelos

_SINKS = json.loads((Path(__file__).parent.parent / "catalog" / "sinks.json").read_text())
SINKS = _SINKS if isinstance(_SINKS, list) else (_SINKS.get("items") or _SINKS.get("sinks"))


def _as_dict(modelos):
    return {m["sku"]: m["quantity"] for m in modelos}


def test_dinale_lee_17_o340l_y_2_e50_del_brief():
    brief = "19 piletas Johnson (17 O340L y 2 E50/18) con pegado de pileta"
    assert _as_dict(extract_pileta_modelos(brief, SINKS)) == {"O340": 17, "E50": 2}


def test_el_sku_corto_tambien_se_reconoce_y_o340_no_se_confunde_con_o340l():
    assert _as_dict(extract_pileta_modelos("17 O340 y 2 E50", SINKS)) == {"O340": 17, "E50": 2}


def test_un_solo_modelo_no_se_toca():
    assert extract_pileta_modelos("2 piletas O340L con pegado", SINKS) == []


def test_sin_piletas_o_sin_texto():
    assert extract_pileta_modelos("mesada de 2 x 0,6 en silestone", SINKS) == []
    assert extract_pileta_modelos(None, SINKS) == []
    assert extract_pileta_modelos("17 O340L y 2 E50/18", []) == []


def _calc(**extra):
    return calculate_quote({
        "client_name": "T", "project": "Dinale", "material": "GRANITO GRIS PERLA 2 ESP",
        "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6}],
        "localidad": "rosario", "plazo": "40 dias", "colocacion": False, **extra,
    })


MODELOS = [{"sku": "O340", "quantity": 17}, {"sku": "E50", "quantity": 2}]


def test_el_pegado_cobra_el_total_de_piletas_y_cada_modelo_su_cantidad():
    r = _calc(pileta="empotrada_johnson", pileta_qty=17, pileta_modelos=MODELOS)
    assert r.get("ok"), r
    (pegado,) = [i for i in r["mo_items"] if i["description"] == "Agujero y pegado pileta"]
    assert pegado["quantity"] == 19                                   # Dux: PEGADOPILETA 19
    por_nombre = {s["name"]: s for s in r["sinks"]}
    assert por_nombre["PILETA JOHNSON O340L"]["quantity"] == 17
    assert por_nombre["PILETA JOHNSON E50/18"]["quantity"] == 2
    assert any("no coincide" in w for w in r.get("warnings", []))     # el modelo había declarado 17


def test_el_precio_sale_del_catalogo_no_de_lo_que_mande_el_modelo():
    r = _calc(pileta="empotrada_johnson", pileta_modelos=[
        {"sku": "O340", "quantity": 1, "unit_price": 1}, {"sku": "E50", "quantity": 1},
    ])
    precios = {s["name"]: s["unit_price"] for s in r["sinks"]}
    # Mismo precio que el camino de un solo modelo (catálogo, con su IVA): 1 no es lo que mandó el modelo.
    solo = _calc(pileta="empotrada_johnson", pileta_qty=1, pileta_sku="O340")["sinks"][0]["unit_price"]
    assert precios["PILETA JOHNSON O340L"] == solo and solo > 1


def test_un_modelo_que_no_existe_no_rompe_y_avisa():
    r = _calc(pileta="empotrada_johnson", pileta_modelos=[
        {"sku": "O340", "quantity": 2}, {"sku": "NOEXISTE999", "quantity": 1},
    ])
    assert r.get("ok"), r
    assert len(r["sinks"]) >= 1
    assert any("NOEXISTE999" in w for w in r.get("warnings", []))


def test_sin_modelos_el_comportamiento_de_siempre():
    r = _calc(pileta="empotrada_johnson", pileta_qty=3, pileta_sku="O340")
    (pegado,) = [i for i in r["mo_items"] if i["description"] == "Agujero y pegado pileta"]
    assert pegado["quantity"] == 3 and r["sinks"][0]["quantity"] == 3
