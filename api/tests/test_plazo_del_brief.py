from app.modules.agent.agent import _extract_quote_info


def test_el_plazo_de_los_chips_se_extrae():
    t = "Cliente: Estudio Prueba - Arq. Laura Test · Ambiente: cocina · Plazo: 30 días\n\nObra en Funes"
    assert _extract_quote_info(t).get("plazo") == "30 días"


def test_sin_plazo_en_el_brief_no_se_inventa():
    assert not _extract_quote_info("Mesada de 2 x 0,6 en Silestone").get("plazo")
