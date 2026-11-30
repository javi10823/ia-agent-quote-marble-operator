"""Prueba 30/11: con 3 materiales en el brief el cálculo salió con las piezas del baño (Purastone) y sin
flete (el modelo mandó skip_flete=true aunque el brief decía «flete a Funes»)."""
from app.modules.agent.router import _extract_calc_pieces_from_dual_read
from app.modules.quote_engine.flete_authority import authorize_skip_flete
from app.modules.quote_engine.multi_material_guard import enforce_text_card
from app.modules.quote_engine.text_parser import is_faldon, parsed_pieces_to_card

SILESTONE, LAVADERO, BANO = "Silestone Blanco Norte 20mm", "Granito Gris Mara", "Purastone Blanco Paloma 20mm"


def _card():
    return parsed_pieces_to_card({"pieces": [
        {"description": "Cocina mesada tramo 1", "largo": 3.2, "prof": 0.62, "material": SILESTONE},
        {"description": "Cocina mesada tramo 2", "largo": 2.1, "prof": 0.62, "material": SILESTONE},
        {"description": "Zócalo trasero", "largo": 5.3, "alto": 0.07, "material": SILESTONE},
        {"description": "Isla", "largo": 2.4, "prof": 1.1, "material": SILESTONE},
        {"description": "Faldón isla", "largo": 2.4, "alto": 0.2, "tipo": "faldon", "material": SILESTONE},
        {"description": "Lavadero mesada", "largo": 1.6, "prof": 0.6, "material": LAVADERO},
        {"description": "Baño mesada", "largo": 1.4, "prof": 0.5, "material": BANO},
        {"description": "Baño zócalo", "largo": 1.4, "alto": 0.1, "material": BANO},
    ]}, SILESTONE)


def test_la_tarjeta_guarda_el_material_principal():
    card = _card()
    assert card["material_principal"] == SILESTONE
    assert {o["material"] for o in card["otros_materiales"]} == {LAVADERO, BANO}


def test_el_calculo_usa_las_piezas_y_el_material_del_despiece_confirmado():
    inputs = {
        "material": "PURASTONE BLANCO PALOMA - 20MM",           # lo que armó el modelo (equivocado)
        "pieces": [{"description": "Mesada baño suite", "largo": 1.4, "prof": 0.5}],
    }
    notes = enforce_text_card(inputs, _card(), "Silestone Blanco Norte 20mm", _extract_calc_pieces_from_dual_read)
    assert inputs["material"] == SILESTONE
    largos = sorted(p["largo"] for p in inputs["pieces"])
    assert largos == [2.1, 2.4, 2.4, 3.2, 5.3]                  # solo las piezas de la cocina
    assert len(notes) == 2


def test_sin_varios_materiales_no_se_toca_nada():
    card = parsed_pieces_to_card({"pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6}]}, SILESTONE)
    inputs = {"material": "OTRO", "pieces": [{"description": "x", "largo": 1}]}
    assert enforce_text_card(inputs, card, SILESTONE, _extract_calc_pieces_from_dual_read) == []
    assert inputs["material"] == "OTRO"


def test_un_despiece_de_plano_no_se_toca():
    inputs = {"material": "X", "pieces": [{"description": "x", "largo": 1}]}
    assert enforce_text_card(inputs, {"source": "MULTI_CROP", "otros_materiales": [{"material": "Y"}]}, "Z",
                             _extract_calc_pieces_from_dual_read) == []
    assert enforce_text_card(inputs, None, "Z", _extract_calc_pieces_from_dual_read) == []


def test_skip_flete_sin_pedido_del_operador_se_descarta():
    assert authorize_skip_flete(True, "Obra en Funes. Con colocación y flete a Funes.")[0] is False
    assert authorize_skip_flete(True, "")[0] is False
    assert authorize_skip_flete(False, "retira en fábrica") == (False, None)


def test_skip_flete_si_el_cliente_retira():
    for t in ("El cliente retira en fábrica", "lo retiran ellos", "sin flete", "no lleva flete", "pasa a buscar"):
        assert authorize_skip_flete(True, t) == (True, None), t


def test_el_regrueso_no_es_un_faldon():
    assert not is_faldon({"description": "Faldón cocina regrueso frente", "largo": 6.5, "alto": 0.02, "tipo": "faldon"})
    assert not is_faldon({"description": "Regrueso frente", "largo": 6.5, "alto": 0.05})
    assert is_faldon({"description": "Faldón isla", "largo": 2.4, "alto": 0.2, "tipo": "faldon"})
