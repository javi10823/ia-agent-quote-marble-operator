import copy

from app.modules.quote_engine.piece_edit import add_piece, edit_piece, remove_piece

DR = {"sectores": [{"id": "s1", "tramos": [{
    "id": "t1", "descripcion": "Lavadero mesada",
    "largo_m": {"valor": 1.6, "status": "CONFIRMADO"}, "ancho_m": {"valor": 0.6, "status": "CONFIRMADO"},
    "m2": {"valor": 0.96}, "_from_text": True,
    "zocalos": [{"lado": "atrás", "ml": 1.6, "alto_m": 0.1}],
    "frentin": [{"lado": "frente", "ml": 1.6, "alto_m": 0.15}],
}]}]}


def fresh():
    return copy.deepcopy(DR)


def test_editar_el_largo_de_la_mesada_recalcula_m2_y_queda_editado():
    dr = fresh()
    assert edit_piece(dr, "t1", {"width_mm": 1700}) is None
    t = dr["sectores"][0]["tramos"][0]
    assert t["largo_m"]["valor"] == 1.7 and t["m2"]["valor"] == 1.02
    assert t["_manual"] is True and "_from_text" not in t          # → origin EDITADO, sin VERIFICAR


def test_renombrar_cambiar_cantidad_y_ancho():
    dr = fresh()
    assert edit_piece(dr, "t1", {"label": "Mesada lavadero", "quantity": 2, "depth_mm": 650}) is None
    t = dr["sectores"][0]["tramos"][0]
    assert t["descripcion"] == "Mesada lavadero" and t["quantity"] == 2 and t["ancho_m"]["valor"] == 0.65


def test_zocalo_se_puede_pasar_a_alzada_y_volver():
    dr = fresh()
    assert edit_piece(dr, "t1-z1", {"type": "alzada", "label": "Alzada del fondo", "depth_mm": 600}) is None
    z = dr["sectores"][0]["tramos"][0]["zocalos"][0]
    assert z["tipo"] == "alzada" and z["nombre"] == "Alzada del fondo" and z["alto_m"] == 0.6
    assert edit_piece(dr, "t1-z1", {"type": "zocalo"}) is None and "tipo" not in z


def test_faldon_edita_medidas():
    dr = fresh()
    assert edit_piece(dr, "t1-f1", {"width_mm": 1400, "depth_mm": 200}) is None
    f = dr["sectores"][0]["tramos"][0]["frentin"][0]
    assert f["ml"] == 1.4 and f["alto_m"] == 0.2 and f["_manual"] is True


def test_errores_claros_y_el_card_no_se_toca():
    dr = fresh()
    snap = copy.deepcopy(dr)
    assert edit_piece(dr, "zzz", {"width_mm": 100}) == "pieza_no_encontrada"
    assert edit_piece(dr, "t1", {"width_mm": 0}) == "medida_invalida"
    assert edit_piece(dr, "t1", {"depth_mm": -5}) == "medida_invalida"
    assert edit_piece(dr, "t1", {"quantity": 0}) == "cantidad_invalida"
    assert edit_piece(dr, "t1", {"type": "faldon"}) == "tipo_no_editable"
    assert edit_piece(dr, "t1-f1", {"type": "zocalo"}) == "tipo_no_editable"
    assert dr == snap


def test_agregar_mesada_zocalo_y_faldon():
    dr = fresh()
    pid, err = add_piece(dr, {"type": "encimera", "label": "Pieza nueva", "width_mm": 1000, "depth_mm": 600})
    assert err is None and pid == "manual_2"
    t = dr["sectores"][0]["tramos"][-1]
    assert t["m2"]["valor"] == 0.6 and t["_manual"] is True
    zid, err = add_piece(dr, {"type": "zocalo", "width_mm": 1000})
    assert err is None and zid == "manual_2-z1"
    assert dr["sectores"][0]["tramos"][-1]["zocalos"][0]["alto_m"] == 0.05
    fid, err = add_piece(dr, {"type": "faldon", "width_mm": 1000, "depth_mm": 150})
    assert err is None and fid == "manual_2-f1"
    assert add_piece(dr, {"type": "encimera", "width_mm": 0})[1] == "medida_invalida"
    assert add_piece(dr, {"type": "banana", "width_mm": 100})[1] == "tipo_invalido"


def test_eliminar_cada_tipo_de_pieza():
    dr = fresh()
    assert remove_piece(dr, "t1-f1") is None and dr["sectores"][0]["tramos"][0]["frentin"] == []
    assert remove_piece(dr, "t1-z1") is None and dr["sectores"][0]["tramos"][0]["zocalos"] == []
    assert remove_piece(dr, "t1") is None and dr["sectores"][0]["tramos"] == []
    assert remove_piece(dr, "t1") == "pieza_no_encontrada"
