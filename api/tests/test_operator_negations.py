import pytest
from app.modules.quote_engine.operator_negations import negaciones, aplicar_negaciones, pileta_negada, ml_declarado


@pytest.mark.parametrize("txt,esperado", [
    ("No cobres agujero de anafe.", {"anafe"}),
    ("sin anafe pero con pileta", {"anafe"}),
    ("sin pileta y con anafe", {"pileta"}),
    ("No lleva pileta ni anafe. Con colocación.", {"pileta", "anafe"}),
    ("no te olvides de cobrar el pulido", set()),
    ("no, cobrá el pulido", set()),
    ("no sé si lleva anafe", set()),
    ("no hay problema con el anafe", set()),
    ("¿lleva anafe?", set()),
    ("No cobres pulido de cantos", {"pulido"}),
    ("Sin zócalos", set()),
    ("cobrá el anafe", set()),
])
def test_casos(txt, esperado):
    assert set(negaciones([txt])) == esperado


def test_gana_la_ultima_mencion():
    assert negaciones(["no cobres el anafe", "sí, cobrale el anafe"]) == {}
    assert negaciones(["cobrá el anafe", "no, sin anafe"]) == {"anafe": True}


def test_ignora_mensajes_del_sistema():
    assert negaciones(["[CONTEXT_CONFIRMED]{\"anafe\": \"sin anafe\"}"]) == {}


def test_aplicar():
    i = {"anafe": True, "pulido": True, "pulido_ml": 3.6, "pileta": "x"}
    c = aplicar_negaciones(i, ["No cobres anafe. No cobres pulido."])
    assert i["anafe"] is False and i["pulido"] is False and i["pulido_ml"] == 0 and set(c) == {"anafe", "pulido", "pulido_ml"}
    j = {"anafe": True}
    assert aplicar_negaciones(j, ["con anafe"]) == [] and j["anafe"] is True


def test_pileta_negada_y_ml():
    assert pileta_negada(["No lleva pileta ni anafe"])
    assert not pileta_negada(["con pileta"])
    assert ml_declarado(["pulido 1,40 ml"], 1.4)
    assert not ml_declarado(["frentín de 1,40 con buña", "pulido"], 1.4)


def test_simular_no_toca_los_inputs():
    from app.modules.quote_engine.operator_negations import simular_negaciones
    i = {"anafe": True, "pulido": True, "pulido_ml": 3.6}
    c = simular_negaciones(i, ["No cobres anafe. No cobres pulido."])
    assert set(c) == {"anafe", "pulido", "pulido_ml"}
    assert i == {"anafe": True, "pulido": True, "pulido_ml": 3.6}
