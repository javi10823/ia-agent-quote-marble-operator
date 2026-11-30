from app.modules.agent.piece_qa import build_piece_context, parse_piece_chat


def test_el_marcador_se_separa_de_la_pregunta():
    assert parse_piece_chat("[PIEZA_CHAT:t1] de donde sale eso?") == ("t1", "de donde sale eso?")
    assert parse_piece_chat("[PIEZA_CHAT:t2-z1]\nqué bacha asumiste?") == ("t2-z1", "qué bacha asumiste?")


def test_un_mensaje_normal_no_es_chat_de_pieza():
    assert parse_piece_chat("Mesada de 2 x 0,6 en Silestone") is None
    assert parse_piece_chat("[DUAL_READ_CONFIRMED]{}") is None
    assert parse_piece_chat(None) is None


def test_el_contexto_trae_la_pieza_el_material_y_el_pedido_sin_estado_interno():
    piece = {"id": "t1", "label": "Lavadero mesada", "type": "encimera", "quantity": 1,
             "width_mm": 1600, "depth_mm": 600, "origin": "IA", "edited": False}
    ctx = build_piece_context(piece, {"material": "GRANITO GRIS MARA", "localidad": "Funes"},
                              "LAVADERO en Granito Gris Mara:\n- Mesada 1,60 x 0,60")
    assert "1.6 x 0.6 m" in ctx and "Lavadero mesada" in ctx and "Funes" in ctx and "Mesada 1,60 x 0,60" in ctx
    assert "patch" not in ctx.lower() and "Paso 2" not in ctx


def test_pieza_inexistente():
    assert "No encuentro" in build_piece_context(None, {}, None)
