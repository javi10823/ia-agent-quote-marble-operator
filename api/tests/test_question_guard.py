import pytest

from app.modules.agent.question_guard import MUTATING_TOOLS, is_pure_question


@pytest.mark.parametrize("msg", [
    "porque cobraste corte 45?",
    "¿Por qué cobraste el flete?",
    "¿Qué pasa si saco el zócalo?",
    "Explicame el descuento arquitecta",
    "[PIEZA_CHAT:R2] ¿de dónde sale esa medida?",
    "cuánto sale con Negro Brasil?",
])
def test_preguntas(msg):
    assert is_pure_question(msg)


@pytest.mark.parametrize("msg", [
    "sacá el corte 45",
    "¿Podés sacar el corte 45? sacalo y recalculá",
    "agregá un zócalo de 2 ml",
    "cambiá el material a Negro Brasil",
    "Cliente: Laura. Mesada de 2 x 0,60 en Rosario",
    "",
    None,
])
def test_ordenes_o_briefs(msg):
    assert not is_pure_question(msg)


def test_las_herramientas_que_cambian_cosas():
    assert {"calculate_quote", "update_quote", "patch_quote_mo", "generate_documents"} == MUTATING_TOOLS
