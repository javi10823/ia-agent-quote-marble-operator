from app.modules.quote_engine.pileta_tipo import forced_pileta_tipo


def test_bacha_de_apoyo_sola_es_apoyo():
    assert forced_pileta_tipo("Mesada 1,40 x 0,50 con zócalo\n- Bacha de apoyo (agujero)") == "apoyo"
    assert forced_pileta_tipo("pileta de apoyo del cliente") == "apoyo"


def test_si_hay_otro_tipo_de_pileta_no_se_fuerza():
    assert forced_pileta_tipo("Pileta Johnson Luxor S171 bajo mesada") is None
    assert forced_pileta_tipo("bacha de apoyo en el baño y pileta empotrada en la cocina") is None
    assert forced_pileta_tipo("Mesada 2 x 0,6 con pileta") is None
    assert forced_pileta_tipo(None) is None
