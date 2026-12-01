"""El PDF de un presupuesto que no cobra el flete (se cobra en el principal) lo aclara."""
from app.modules.agent.router import FLETE_EN_PRINCIPAL_NOTA, notes_for_pdf


def test_hermano_sin_notas_recibe_la_aclaracion():
    assert notes_for_pdf(None, {"dual_read_result": {"flete_en_principal": True}}) == FLETE_EN_PRINCIPAL_NOTA


def test_se_suma_a_las_notas_del_operador_sin_duplicarse():
    bd = {"dual_read_result": {"flete_en_principal": True}}
    una = notes_for_pdf("Cliente retira.", bd)
    assert una == "Cliente retira.\n" + FLETE_EN_PRINCIPAL_NOTA
    assert notes_for_pdf(una, bd) == una


def test_el_principal_no_lleva_la_aclaracion():
    assert notes_for_pdf("Hola", {"dual_read_result": {}}) == "Hola"
    assert notes_for_pdf(None, None) is None
