from app.modules.quote_engine.pileta_tipo import forced_pileta_tipo


def test_bacha_de_apoyo_sola_es_apoyo():
    assert forced_pileta_tipo("Mesada 1,40 x 0,50 con zócalo\n- Bacha de apoyo (agujero)") == "apoyo"
    assert forced_pileta_tipo("pileta de apoyo del cliente") == "apoyo"


def test_si_hay_otro_tipo_de_pileta_no_se_fuerza():
    assert forced_pileta_tipo("Pileta Johnson Luxor S171 bajo mesada") is None
    assert forced_pileta_tipo("bacha de apoyo en el baño y pileta empotrada en la cocina") is None
    assert forced_pileta_tipo("Mesada 2 x 0,6 con pileta") is None
    assert forced_pileta_tipo(None) is None


def test_notas_del_plano_se_suman_al_texto_y_fuerzan_apoyo():
    from app.modules.quote_engine.pileta_tipo import forced_pileta_tipo, notas_del_plano_text

    qb = {"dual_read_result": {"notas_del_plano": ["Pileta de apoyo (la provee el cliente)", "Zócalo 70 mm"]}}
    texto = "baño según plano adjunto. " + notas_del_plano_text(qb)
    assert forced_pileta_tipo(texto) == "apoyo"


def test_notas_del_plano_sin_datos_no_rompe():
    from app.modules.quote_engine.pileta_tipo import notas_del_plano_text

    assert notas_del_plano_text(None) == ""
    assert notas_del_plano_text({"dual_read_result": {}}) == ""
    assert notas_del_plano_text({"dual_read_result": {"notas_del_plano": None}}) == ""
