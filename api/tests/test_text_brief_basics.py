"""Prueba limpia 30/11: cliente y obra desde los chips, alzada como alzada, colocación sin partir «isla»."""
from app.modules.agent.agent import _extract_quote_info
from app.modules.agent.router import _extract_calc_pieces_from_dual_read, _serialize_dual_read_to_pieces
from app.modules.quote_engine.calculator import _detect_ambiente, calculate_quote
from app.modules.quote_engine.text_parser import parsed_pieces_to_card

CHIPS = "Cliente: Estudio Prueba - Arq. Laura Test · Ambiente: cocina con isla, lavadero y baño suite · Plazo: 30 días\n\n"
BRIEF = "Obra en Funes (casa nueva). Con colocación y flete a Funes. Descuento 5% arquitecta.\n\nCOCINA en Silestone Blanco Norte 20mm:\n- Mesada tramo 1: 3,20 x 0,62"


def test_el_cliente_no_arrastra_el_rotulo_de_los_chips():
    info = _extract_quote_info(CHIPS + BRIEF)
    assert info["client_name"] == "Estudio Prueba - Arq. Laura Test"
    assert "Ambiente" not in info["client_name"]


def test_la_obra_es_el_ambiente_del_chip_y_no_la_primera_linea_del_brief():
    info = _extract_quote_info(CHIPS + BRIEF)
    assert info["project"] == "cocina con isla, lavadero y baño suite"
    assert info["plazo"] == "30 días"


def test_obra_en_prosa_no_es_un_titulo():
    assert "project" not in _extract_quote_info("Obra en Funes (casa nueva). Con colocación. Silestone, mesada 2 x 0,6")


def test_una_obra_con_titulo_sigue_funcionando():
    assert _extract_quote_info("Cliente: Munge, Obra: A1335")["project"] == "A1335"
    assert _extract_quote_info("Cliente: DYSCON S.A. OBRA: Unidad 5 MATERIAL: Silestone")["project"] == "Unidad 5"


def test_sin_chips_todo_igual_que_antes():
    assert _extract_quote_info("Cliente: Pérez, Obra: Casa Laprida")["client_name"] == "Pérez"


def _card():
    return parsed_pieces_to_card({"pieces": [
        {"description": "Mesada tramo 1", "largo": 3.2, "prof": 0.62},
        {"description": "Alzada corrida", "largo": 3.2, "alto": 0.60},
        {"description": "Zócalo trasero", "largo": 5.3, "alto": 0.07},
    ]})


def test_la_alzada_se_muestra_y_se_calcula_como_alzada_no_como_zocalo():
    card = _card()
    piezas = _serialize_dual_read_to_pieces(card)
    assert [p["type"] for p in piezas] == ["encimera", "alzada", "zocalo"]
    assert piezas[1]["label"].startswith("Alzada") and "alzada alzada" not in piezas[1]["label"].lower()
    calc = _extract_calc_pieces_from_dual_read(card)
    assert [c["description"].split()[0] for c in calc] == ["Mesada", "Alzada", "Zócalo"]


def test_con_alzada_las_tomas_de_corriente_se_cobran():
    calc = _extract_calc_pieces_from_dual_read(_card())
    r = calculate_quote({"client_name": "T", "project": "Cocina", "material": "Silestone Blanco Norte 20mm",
                         "pieces": calc, "localidad": "funes", "plazo": "30", "tomas_qty": 2})
    assert any(m["description"] == "Agujero toma corriente" and m["quantity"] == 2 for m in r["mo_items"])


def test_isla_no_parte_la_colocacion_en_dos_ambientes():
    assert _detect_ambiente("Isla mesada") is None
    assert _detect_ambiente("Cocina mesada tramo 1") == "Cocina"
    r = calculate_quote({"client_name": "T", "project": "Cocina", "material": "Silestone Blanco Norte 20mm",
                         "pieces": [{"description": "Cocina mesada tramo 1", "largo": 3.2, "prof": 0.62},
                                    {"description": "Isla mesada", "largo": 2.4, "prof": 1.1}],
                         "localidad": "funes", "plazo": "30", "colocacion": True})
    colocaciones = [m for m in r["mo_items"] if m["description"].startswith("Colocación")]
    assert len(colocaciones) == 1 and colocaciones[0]["description"] == "Colocación"
