"""El validador no marca error cuando el calculador sumó m² por regrueso declarado sin piezas.

Hallazgo de la revisión Opus del 01/12: el brief de referencia (Silestone, «Regrueso frente 6,50 ml»)
daba «material_m2=9.015 no coincide con suma de piezas=8.69» y bloqueaba generar por el chat.
"""
from app.modules.agent.tools.validation_tool import _check_piece_m2


def _qdata(**extra):
    d = {
        "piece_details": [
            {"description": "Mesada", "largo": 3.2, "dim2": 0.62, "m2": 1.984, "quantity": 1},
        ],
        "material_m2": 2.31,  # 1.984 + 6.5 × 0.05
        "regrueso": True,
        "regrueso_ml": 6.5,
    }
    d.update(extra)
    return d


def test_regrueso_sin_piezas_no_da_error_falso():
    errors, _ = _check_piece_m2(_qdata())
    assert errors == []


def test_sin_regrueso_declarado_sigue_detectando_diferencias_reales():
    errors, _ = _check_piece_m2(_qdata(regrueso=False, regrueso_ml=0))
    assert any("no coincide con suma de piezas" in e for e in errors)
