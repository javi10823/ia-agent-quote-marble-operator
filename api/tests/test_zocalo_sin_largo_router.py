"""Zócalo dibujado sin cota de largo: se ve en el despiece (0 + VERIFICAR) y no se cotiza hasta completarlo."""
from app.modules.quote_engine.scanned_plan_pieces import build_dual_result

DATA = {"mesadas": [{"nombre": "Cocina", "tramos": [{"largo": [1.44], "ancho": [0.62]}, {"largo": [], "ancho": [0.62]}],
    "extras": [{"tipo": "zocalo", "alto": None, "tramo": 1, "lado": "trasero"},
               {"tipo": "zocalo", "alto": None, "tramo": 2, "lado": "trasero"}]}]}


def test_zocalo_sin_largo_se_ve_para_verificar_y_no_se_cotiza():
    from app.modules.agent.router import _extract_calc_pieces_from_dual_read, _serialize_dual_read_to_pieces
    dual = build_dual_result(DATA, [1.44, 0.62, 0.05])
    vistos = [p for p in _serialize_dual_read_to_pieces(dual) if p["type"] == "zocalo"]
    assert len(vistos) == 2
    vacio = [p for p in vistos if p["width_mm"] == 0][0]
    assert vacio["needs_review"] and "completá el largo" in vacio["review_reason"]
    calc = [p for p in _extract_calc_pieces_from_dual_read(dual) if "Zócalo" in p["description"]]
    assert [p["largo"] for p in calc] == [1.44]
