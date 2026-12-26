from app.modules.agent.agent import _extract_quote_info


def test_el_plazo_de_los_chips_se_extrae():
    t = "Cliente: Estudio Prueba - Arq. Laura Test · Ambiente: cocina · Plazo: 30 días\n\nObra en Funes"
    assert _extract_quote_info(t).get("plazo") == "30 días"


def test_sin_plazo_en_el_brief_no_se_inventa():
    assert not _extract_quote_info("Mesada de 2 x 0,6 en Silestone").get("plazo")


_BRIEF_NAVEGADOR = (
    "Cliente: javier olivieri · Ambiente: cocina · Plazo: 2 semanas\r\n\r\n"
    "mesada de silestone blanco norte de 2 x 0,60  con pileta integrada en rosario con colocacion"
)


def test_brief_con_saltos_de_navegador_lee_los_chips():
    """El textarea manda \\r\\n: antes los chips no se separaban y el cliente quedaba «X · Ambiente:»."""
    info = _extract_quote_info(_BRIEF_NAVEGADOR)
    assert info.get("client_name", "").lower() == "javier olivieri"
    assert info.get("plazo") == "2 semanas"
    assert (info.get("project") or "").lower() == "cocina"


def test_material_no_incluye_las_medidas():
    info = _extract_quote_info(_BRIEF_NAVEGADOR)
    assert info.get("material", "").lower() == "silestone blanco norte"
