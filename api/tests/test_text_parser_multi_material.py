"""Un brief con dos materiales: el presupuesto calcula uno y avisa del otro (no los mezcla)."""
from app.modules.quote_engine import text_parser
from app.modules.quote_engine.piece_review import plan_warnings
from app.modules.quote_engine.text_parser import parsed_pieces_to_card, split_by_material

LEATHER = "Granito Negro Brasil Leather"
EXTRA = "Granito Negro Brasil Extra"


def _araya():
    """Piezas del presupuesto Araya-Genova (Dux 6521)."""
    return {"pieces": [
        {"description": "Parrilla", "largo": 1.84, "prof": 0.62, "material": LEATHER},
        {"description": "Parrilla faja", "largo": 1.84, "prof": 0.40, "material": LEATHER},
        {"description": "Parrilla faja", "largo": 1.84, "prof": 0.20, "material": LEATHER},
        {"description": "Pieza A", "largo": 0.805, "prof": 0.575, "material": EXTRA},
        {"description": "Pieza B", "largo": 0.805, "prof": 0.58, "material": EXTRA},
        {"description": "Zócalo", "largo": 4.375, "alto": 0.10, "material": EXTRA},
    ]}


def _largos(card):
    return [t["largo_m"]["valor"] for t in card["sectores"][0]["tramos"]]


def test_el_material_principal_se_queda_y_el_otro_queda_afuera():
    card = parsed_pieces_to_card(_araya(), "Negro Brasil Leather")
    assert _largos(card) == [1.84, 1.84, 1.84]                      # solo la parrilla
    assert [z for t in card["sectores"][0]["tramos"] for z in t["zocalos"]] == []
    assert card["requires_human_review"] is True
    (otro,) = card["otros_materiales"]
    assert otro["material"] == EXTRA and len(otro["piezas"]) == 3


def test_sin_material_conocido_el_principal_es_el_primero_nombrado():
    card = parsed_pieces_to_card(_araya())
    assert _largos(card) == [1.84, 1.84, 1.84]


def test_si_el_principal_es_el_segundo_nombrado_se_respeta():
    card = parsed_pieces_to_card(_araya(), "Negro Brasil Extra")
    assert _largos(card) == [0.805, 0.805] and card["otros_materiales"][0]["material"] == LEATHER


def test_el_aviso_lista_las_piezas_que_quedaron_afuera():
    card = parsed_pieces_to_card(_araya(), "Negro Brasil Leather")
    (w,) = plan_warnings(card)
    assert w == (
        f"El brief también pide {EXTRA}: esas piezas (0,805 x 0,575, 0,805 x 0,58, 4,375 x 0,10) "
        "NO están en este presupuesto, que calcula un solo material. "
        "Hacé un presupuesto aparte para ese material."
    )


def test_un_solo_material_no_cambia_nada():
    parsed = {"pieces": [
        {"description": "Mesada", "largo": 2.0, "prof": 0.6, "material": LEATHER},
        {"description": "Zócalo", "largo": 2.0, "alto": 0.1, "material": LEATHER},
    ]}
    card = parsed_pieces_to_card(parsed, LEATHER)
    assert card["otros_materiales"] == [] and card["requires_human_review"] is False
    assert plan_warnings(card) == []


def test_sin_etiquetas_no_cambia_nada():
    pieces = [{"description": "Mesada", "largo": 2.0, "prof": 0.6}]
    assert split_by_material(pieces, "Silestone") == (pieces, [])


def test_nombres_parecidos_se_toman_como_el_mismo_material():
    pieces = [
        {"description": "a", "largo": 1, "prof": 0.6, "material": "Negro Brasil Leather"},
        {"description": "b", "largo": 1, "prof": 0.6, "material": "Granito Negro Brasil Leather"},
    ]
    keep, otros = split_by_material(pieces, "negro brasil leather")
    assert len(keep) == 2 and otros == []


def test_el_prompt_pide_etiquetar_material_solo_si_hay_mas_de_uno():
    assert "Material por pieza" in text_parser.PARSE_SYSTEM
    assert "NO incluyas el campo `material`" in text_parser.PARSE_SYSTEM
