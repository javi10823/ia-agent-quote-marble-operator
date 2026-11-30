"""El faldón es un frentín (cobra FALDON + CORTE45 por ml): no se confunde con el zócalo."""
from app.modules.agent.router import (
    _extract_calc_pieces_from_dual_read,
    _serialize_dual_read_to_pieces,
)
from app.modules.quote_engine import text_parser
from app.modules.quote_engine.text_parser import is_faldon, parsed_pieces_to_card


def _tramo(card, i=0):
    return card["sectores"][0]["tramos"][i]


def test_el_bano_de_dux_7222_faldon_y_zocalo_quedan_separados():
    """Dux 7222: 1,20 x 0,30 + zócalo 1,80 ml x 0,10 + faldón 1,20 x 0,10."""
    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
        {"description": "Zócalo", "largo": 1.8, "alto": 0.1},
        {"description": "Faldón", "largo": 1.2, "alto": 0.1, "tipo": "faldon"},
    ]})
    t = _tramo(card)
    assert [(z["ml"], z["alto_m"]) for z in t["zocalos"]] == [(1.8, 0.1)]
    assert [(f["ml"], f["alto_m"]) for f in t["frentin"]] == [(1.2, 0.1)]


def test_dinale_dux_7254_faldones_con_cantidad():
    """0,80 x 0,50 x3 con faldón 0,25 x3; 2,02 x 0,50 x4 con faldón 0,25 y zócalo 0,15 x4."""
    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada", "largo": 0.8, "prof": 0.5, "quantity": 3},
        {"description": "Faldón", "largo": 0.8, "alto": 0.25, "tipo": "faldon", "quantity": 3},
        {"description": "Mesada", "largo": 2.02, "prof": 0.5, "quantity": 4},
        {"description": "Faldón", "largo": 2.02, "alto": 0.25, "tipo": "faldon", "quantity": 4},
        {"description": "Zócalo", "largo": 2.02, "alto": 0.15, "quantity": 4},
    ]})
    a, b = _tramo(card, 0), _tramo(card, 1)
    assert [f["quantity"] for f in a["frentin"]] == [3] and a["zocalos"] == []
    assert [f["quantity"] for f in b["frentin"]] == [4]
    assert [(z["ml"], z["alto_m"], z["quantity"]) for z in b["zocalos"]] == [(2.02, 0.15, 4)]
    # faldón ml totales como los cobra Dux: 0,80 x3 + 2,02 x4 = 10,48 ml
    ml = sum(f["ml"] * f["quantity"] for t in card["sectores"][0]["tramos"] for f in t["frentin"])
    assert round(ml, 2) == 10.48


def test_el_codigo_reconoce_el_faldon_por_la_descripcion_aunque_el_modelo_no_lo_marque():
    assert is_faldon({"description": "Faldón frente", "largo": 1.4, "alto": 0.21})
    assert is_faldon({"description": "1,40 X 0,21 FALDON"})
    assert is_faldon({"description": "Frentín", "largo": 1, "alto": 0.05})
    assert not is_faldon({"description": "Zócalo faldón trasero", "largo": 1, "alto": 0.1})
    assert not is_faldon({"description": "Zócalo trasero", "largo": 1, "alto": 0.1})


def test_el_faldon_hereda_la_cantidad_de_la_mesada_como_el_zocalo():
    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada", "largo": 2.0, "prof": 0.6, "quantity": 5},
        {"description": "Faldón", "largo": 2.0, "alto": 0.25, "tipo": "faldon"},
    ]})
    (f,) = _tramo(card)["frentin"]
    assert f["quantity"] == 5 and f["m2"] == 2.5


def test_el_despiece_muestra_el_faldon_como_pieza_propia():
    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada", "largo": 1.2, "prof": 0.3},
        {"description": "Faldón", "largo": 1.2, "alto": 0.1, "tipo": "faldon"},
    ]})
    pieces = _serialize_dual_read_to_pieces(card)
    faldones = [p for p in pieces if p["type"] == "faldon"]
    assert len(faldones) == 1 and (faldones[0]["width_mm"], faldones[0]["depth_mm"]) == (1200.0, 100.0)
    assert faldones[0]["label"].startswith("Faldón")


def test_el_calculo_recibe_el_faldon_para_cobrar_faldon_y_corte45():
    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada", "largo": 1.2, "prof": 0.3},
        {"description": "Faldón", "largo": 1.2, "alto": 0.1, "tipo": "faldon"},
    ]})
    calc = _extract_calc_pieces_from_dual_read(card)
    f = next(p for p in calc if p["description"].lower().startswith("faldón"))
    assert (f["largo"], f["alto"]) == (1.2, 0.1)


def test_sin_faldon_el_resultado_no_cambia():
    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada", "largo": 2.0, "prof": 0.6},
        {"description": "Zócalo", "largo": 2.0, "alto": 0.05},
    ]})
    t = _tramo(card)
    assert t["frentin"] == [] and len(t["zocalos"]) == 1


def test_el_prompt_explica_el_faldon():
    assert "Faldón" in text_parser.PARSE_SYSTEM and '"tipo": "faldon"' in text_parser.PARSE_SYSTEM
