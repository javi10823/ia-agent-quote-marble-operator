"""PUT /catalog/config no borra ajustes que el bloque (cargado antes) no conocía."""
from app.modules.catalog.router import completar_claves_faltantes as completar


def test_repone_claves_ausentes_a_cualquier_profundidad():
    actual = {"ai_engine": {"taller_rules_mode": "enforce", "max_examples": 1}, "contexto": {"bloqueo_activo": True}}
    nuevo = {"ai_engine": {"max_examples": 2}}
    out = completar(nuevo, actual)
    assert out["ai_engine"]["taller_rules_mode"] == "enforce"
    assert out["ai_engine"]["max_examples"] == 2  # lo que trae el bloque se respeta
    assert out["contexto"]["bloqueo_activo"] is True


def test_no_pisa_valores_que_el_bloque_si_trae():
    assert completar({"a": {"b": 1}}, {"a": {"b": 9}}) == {"a": {"b": 1}}


def test_listas_y_valores_simples_quedan_como_vienen():
    assert completar({"x": [1]}, {"x": [1, 2, 3]}) == {"x": [1]}
    assert completar({"x": 0}, {"x": 5}) == {"x": 0}


def test_no_rompe_con_tipos_distintos():
    assert completar({"a": 1}, {"a": {"b": 2}}) == {"a": 1}
    assert completar([1], {"a": 1}) == [1]
