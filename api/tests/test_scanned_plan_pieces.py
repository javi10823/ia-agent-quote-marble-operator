"""Despiece de plano escaneado armado con cotas transcriptas (plano real COT-01)."""
from app.modules.quote_engine.piece_review import plan_warnings, tramo_review_reason
from app.modules.quote_engine.scanned_plan_pieces import acceptable, build_dual_result, parse_json_object

COTAS = [0.6, 0.64, 0.42, 1.36, 0.59, 0.98]
AREAS = [1.53, 0.59, 2.12]
REAL = {"mesadas": [
    {"nombre": "Mesada 1", "con_pileta": True, "tramos": [
        {"largo": [1.36], "ancho": [0.6]}, {"largo": [0.59, 0.6], "ancho": [0.6]}]},
    {"nombre": "Mesada 2", "con_pileta": False, "tramos": [{"largo": [0.98], "ancho": [0.6]}]},
]}


def _tramos(r):
    return r["sectores"][0]["tramos"]


def test_arma_las_tres_piezas_del_plano_real():
    r = build_dual_result(REAL, COTAS)
    t = _tramos(r)
    assert [(x["largo_m"]["valor"], x["ancho_m"]["valor"]) for x in t] == [(1.36, 0.6), (1.19, 0.6), (0.98, 0.6)]
    assert t[0]["features"]["sink_simple"] and "(con pileta)" in t[0]["descripcion"]


def test_la_suma_se_marca_verificar_y_lo_directo_no():
    t = _tramos(build_dual_result(REAL, COTAS))
    assert tramo_review_reason(t[0]) is None
    assert "0.59 + 0.60" in tramo_review_reason(t[1])


def test_numero_fuera_de_las_cotas_no_pasa():
    r = build_dual_result({"mesadas": [{"nombre": "M", "tramos": [{"largo": [2.4], "ancho": [0.6]}]}]}, COTAS)
    largo = _tramos(r)[0]["largo_m"]
    assert largo["valor"] is None and largo["status"] == "DUDOSO"


def test_lista_vacia_o_demasiados_sumandos_queda_sin_medida():
    r = build_dual_result({"mesadas": [{"tramos": [{"largo": [], "ancho": [0.6, 0.6, 0.6, 0.6]}]}]}, COTAS)
    t = _tramos(r)[0]
    assert t["largo_m"]["valor"] is None and t["ancho_m"]["valor"] is None


def test_sin_piezas_devuelve_none():
    assert build_dual_result({"mesadas": []}, COTAS) is None
    assert build_dual_result({}, COTAS) is None


def test_acceptable_usa_los_m2_impresos():
    ok = build_dual_result(REAL, COTAS)
    assert acceptable(ok, AREAS) and acceptable(ok, [])
    mala = build_dual_result({"mesadas": [{"tramos": [{"largo": [0.98], "ancho": [0.6]}]}]}, COTAS)
    assert not acceptable(mala, AREAS)     # 0,59 m² contra 2,12
    assert not acceptable(None, AREAS)


def test_con_plan_areas_el_aviso_de_suma_no_salta_si_cierra():
    r = build_dual_result(REAL, COTAS)
    r["plan_areas_m2"] = AREAS
    assert not any("suman" in w for w in plan_warnings(r))


def test_completa_la_pata_que_falta_de_la_L():
    # El modelo (prueba real) devolvió solo 1,36 x 0,60 para la mesada 1 de 1,53 m².
    data = {"mesadas": [
        {"nombre": "Mesada 1", "con_pileta": True, "superficie_impresa_m2": 1.53,
         "tramos": [{"largo": [1.36], "ancho": [0.6]}]},
        {"nombre": "Mesada 2", "superficie_impresa_m2": 0.59, "tramos": [{"largo": [0.98], "ancho": [0.6]}]},
    ]}
    cotas = [0.6, 0.64, 0.42, 1.36, 0.59, 0.98]
    r = build_dual_result(data, cotas, AREAS)
    t = _tramos(r)
    assert [(x["largo_m"]["valor"], x["ancho_m"]["valor"]) for x in t] == [(1.36, 0.6), (1.19, 0.6), (0.98, 0.6)]
    assert "verificala" in tramo_review_reason(t[1])
    assert acceptable(r, AREAS)


def test_no_agrega_pata_si_la_mesada_ya_cierra_o_no_hay_cota_que_sirva():
    ok = build_dual_result({"mesadas": [{"nombre": "M", "superficie_impresa_m2": 0.59,
                                          "tramos": [{"largo": [0.98], "ancho": [0.6]}]}]}, COTAS, AREAS)
    assert len(_tramos(ok)) == 1
    sin = build_dual_result({"mesadas": [{"nombre": "M", "superficie_impresa_m2": 1.53,
                                           "tramos": [{"largo": [1.36], "ancho": [0.6]}]}]}, [1.36, 0.6, 0.98], AREAS)
    assert len(_tramos(sin)) == 1


def test_la_superficie_debe_figurar_entre_los_m2_del_plano():
    d = {"mesadas": [{"nombre": "M", "superficie_impresa_m2": 9.9, "tramos": [{"largo": [1.36], "ancho": [0.6]}]}]}
    assert len(_tramos(build_dual_result(d, COTAS, AREAS))) == 1


# ── L con cotas exteriores (plano de prueba 01/12: 280 / 180 / 62) ──
COTAS_L = [2.8, 0.62, 1.8]


def _l(menos):
    tramo2 = {"largo": [1.8], "ancho": [0.62]}
    if menos is not None:
        tramo2["menos"] = menos
    return {"mesadas": [{"nombre": "Mesada L", "tramos": [{"largo": [2.8], "ancho": [0.62]}, tramo2]}]}


def test_l_con_cotas_exteriores_no_cuenta_la_esquina_dos_veces():
    t = _tramos(build_dual_result(_l([0.62]), COTAS_L))
    assert [(x["largo_m"]["valor"], x["ancho_m"]["valor"]) for x in t] == [(2.8, 0.62), (1.18, 0.62)]
    assert "menos 0.62" in tramo_review_reason(t[1])
    assert tramo_review_reason(t[0]) is None


def test_menos_con_numero_fuera_de_las_cotas_se_ignora():
    t = _tramos(build_dual_result(_l([0.5]), COTAS_L))
    assert t[1]["largo_m"]["valor"] == 1.8 and t[1]["largo_m"]["status"] == "CONFIRMADO"


def test_menos_que_deja_el_largo_en_cero_se_ignora():
    r = build_dual_result({"mesadas": [{"tramos": [{"largo": [0.62], "menos": [0.62], "ancho": [0.62]}]}]}, COTAS_L)
    assert _tramos(r)[0]["largo_m"]["valor"] == 0.62


def test_sin_menos_todo_sigue_igual():
    t = _tramos(build_dual_result(_l(None), COTAS_L))
    assert t[1]["largo_m"]["valor"] == 1.8


# ── el modelo a veces rodea el JSON de texto (prod 01/12: JSONDecodeError y se descartaba el armado) ──
def test_json_con_texto_antes_y_despues():
    d = parse_json_object('Acá está el despiece:\n{"mesadas": [{"nombre": "M {1}", "tramos": []}]}\nListo.')
    assert d["mesadas"][0]["nombre"] == "M {1}"


def test_json_entre_backticks():
    assert parse_json_object('```json\n{"mesadas": []}\n```') == {"mesadas": []}


def test_json_limpio_y_anidado():
    assert parse_json_object('{"a": {"b": [1, 2]}}') == {"a": {"b": [1, 2]}}


def test_sin_json_sigue_fallando():
    import json
    import pytest
    with pytest.raises(json.JSONDecodeError):
        parse_json_object("No puedo ver el plano.")
    with pytest.raises(json.JSONDecodeError):
        parse_json_object("")


# ── Zócalos, alzadas y faldones que el plano dibuja ─────────────────────────
from app.modules.quote_engine.scanned_plan_pieces import alturas_de_notas  # noqa: E402
from app.modules.quote_engine.piece_review import zocalo_review_reason  # noqa: E402

COTAS_X = [1.65, 4.37, 1.99, 0.60, 0.65, 1.16, 1.59, 0.62]
NOTAS_X = ["Zócalo de granito 0,10", "Faldón 4 cm", "Zócalo 7 cm", "Alzada"]
SOLO_NOMBRES = ["Zócalo", "Alzada", "Faldón"]


def _con_extras(extras, notas=NOTAS_X):
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [{"largo": [4.37], "ancho": [0.62]}], "extras": extras}]}
    return build_dual_result(data, COTAS_X, None, notas)


def test_notas_a_metros():
    assert alturas_de_notas(NOTAS_X) == [0.1, 0.04, 0.07]
    assert alturas_de_notas(["Zócalo 70 mm"]) == [0.07]


def test_zocalo_alzada_y_faldon_entran_al_tramo_y_se_marcan_verificar():
    r = _con_extras([
        {"tipo": "zocalo", "largo": [1.65], "alto": 0.10},
        {"tipo": "alzada", "largo": [0.60], "alto": 0.65},
        {"tipo": "faldon", "largo": [1.59], "alto": 0.04},
    ])
    t = _tramos(r)[0]
    assert [z["tipo"] for z in t["zocalos"]] == ["zocalo", "alzada"]
    # el largo del zócalo sale del tramo (trasero = largo 4,37), no de la cota que eligió el modelo
    assert (t["zocalos"][0]["ml"], t["zocalos"][0]["alto_m"], t["zocalos"][0]["m2"]) == (4.37, 0.1, 0.44)
    assert t["zocalos"][1]["m2"] == 0.39
    assert (t["frentin"][0]["ml"], t["frentin"][0]["alto_m"]) == (1.59, 0.04)
    for item in (*t["zocalos"], *t["frentin"]):
        assert item["status"] == "UNANCHORED"
        assert "Verificalo" in zocalo_review_reason(item)


def test_extras_no_cambian_los_m2_de_mesada():
    sin = _con_extras([])
    con = _con_extras([{"tipo": "zocalo", "largo": [1.65], "alto": 0.10}])
    assert _tramos(sin)[0]["m2"] == _tramos(con)[0]["m2"]


def test_el_largo_que_propone_el_modelo_para_un_zocalo_se_ignora():
    r = _con_extras([{"tipo": "zocalo", "largo": [3.33], "alto": 0.10}])
    z = _tramos(r)[0]["zocalos"]
    assert len(z) == 1 and z[0]["ml"] == 4.37 and z[0]["status"] == "UNANCHORED"


def test_zocalo_de_un_tramo_sin_largo_queda_en_0_para_completar():
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [{"largo": [2.16], "ancho": [0.55]}, {"largo": [], "ancho": [0.55]}],
                         "extras": [{"tipo": "zocalo", "tramo": 2, "lado": "trasero", "alto": None}]}]}
    r = build_dual_result(data, [2.16, 0.55])
    z = _tramos(r)[1]["zocalos"]
    assert len(z) == 1 and z[0]["ml"] == 0.0
    assert any("sin cota de largo" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_alzada_con_largo_inventado_se_descarta_con_aviso():
    r = _con_extras([{"tipo": "alzada", "largo": [3.33], "alto": 0.60}])
    assert _tramos(r)[0]["zocalos"] == []
    assert any("largo" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_zocalo_sin_alto_usa_5cm_marcado_y_alzada_sin_alto_se_descarta():
    r = _con_extras([{"tipo": "zocalo", "largo": [1.65], "alto": None},
                     {"tipo": "alzada", "largo": [0.60], "alto": None}], notas=SOLO_NOMBRES)
    t = _tramos(r)[0]
    assert len(t["zocalos"]) == 1 and t["zocalos"][0]["alto_m"] == 0.05
    assert "por defecto" in t["zocalos"][0]["unanchored_reason"]


def test_alto_que_no_figura_en_lo_leido_se_conserva_en_verificar():
    # Caso ECIC: faldón de 0,04 que no estaba entre las cotas ni los textos.
    r = _con_extras([{"tipo": "faldon", "largo": [1.59], "alto": 0.04}], notas=SOLO_NOMBRES)
    f = _tramos(r)[0]["frentin"][0]
    assert f["alto_m"] == 0.04 and f["status"] == "UNANCHORED"
    assert "no figura entre las medidas leídas" in f["unanchored_reason"]


def test_zocalo_de_cabecera_mide_el_ancho_del_tramo():
    r = _con_extras([{"tipo": "zocalo", "lado": "cabecera", "alto": 0.10}])
    z = _tramos(r)[0]["zocalos"][0]
    assert z["ml"] == 0.62 and "cabecera" in z["unanchored_reason"]


def test_zocalo_en_el_frente_se_descarta_con_aviso():
    # Leo r80: el modelo puso un zócalo de 4,37 en el frente de la U (lado libre).
    r = _con_extras([{"tipo": "zocalo", "lado": "frente", "alto": 0.10}])
    assert _tramos(r)[0]["zocalos"] == []
    assert any("frente" in a["texto"] and "descartó" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_un_solo_trasero_y_hasta_dos_cabeceras_por_tramo():
    r = _con_extras([{"tipo": "zocalo", "lado": "trasero", "alto": 0.1},
                     {"tipo": "zocalo", "lado": "fondo contra pared", "alto": 0.1},
                     {"tipo": "zocalo", "lado": "cabecera izquierda", "alto": 0.1},
                     {"tipo": "zocalo", "lado": "cabecera derecha", "alto": 0.1},
                     {"tipo": "zocalo", "lado": "lateral extra", "alto": 0.1}])
    assert sorted(z["ml"] for z in _tramos(r)[0]["zocalos"]) == [0.62, 0.62, 4.37]


def test_clase_de_lado():
    from app.modules.quote_engine.scanned_plan_pieces import clase_de_lado
    assert clase_de_lado("brazo vertical izquierdo (contra pared)") == "trasero"
    assert clase_de_lado("cabecera superior pata vertical") == "cabecera"
    assert clase_de_lado("brazo horizontal inferior (frente)") == "frente"
    assert clase_de_lado("") == "trasero"


def test_segunda_pata_de_l_con_esquina_restada_suma_la_esquina_al_trasero():
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [
        {"largo": [2.16], "ancho": [0.55]}, {"largo": [1.90], "menos": [0.55], "ancho": [0.55]}],
        "extras": [{"tipo": "zocalo", "tramo": 2, "lado": "trasero", "alto": None}]}]}
    t = _tramos(build_dual_result(data, [2.16, 1.90, 0.55]))
    assert t[1]["largo_m"]["valor"] == 1.35 and t[1]["zocalos"][0]["ml"] == 1.9


def test_tipo_desconocido_se_ignora():
    assert _tramos(_con_extras([{"tipo": "pileta", "largo": [1.65], "alto": 0.1}]))[0]["zocalos"] == []


# ── Revestimiento (no es piedra): caso isla en L ──────────────────────────────
COTAS_ISLA = [0.71, 0.99, 0.90, 0.78, 0.97, 1.01]
NOTAS_REV = ["LATERAL de mármol", "mesada - DEFINIR", "revestimiento simil madera"]


def _isla(extras, notas):
    data = {"mesadas": [{"nombre": "Isla", "tramos": [{"largo": [0.99], "ancho": [0.71]}], "extras": extras}]}
    return build_dual_result(data, COTAS_ISLA, None, notas)


def test_revestimiento_no_entra_como_faldon_pero_el_lateral_de_isla_si():
    r = _isla([
        {"tipo": "faldon", "largo": [0.97], "alto": 0.78, "lado": "frente"},
        {"tipo": "faldon", "largo": [0.71], "alto": 0.90, "lado": "lateral"},
    ], NOTAS_REV)
    t = _tramos(r)[0]
    assert [(f["ml"], f["alto_m"]) for f in t["frentin"]] == [(0.71, 0.9)]
    textos = [a["texto"] for a in r["sectores"][0]["ambiguedades"]]
    assert any("revestimiento" in x and "0.97" in x for x in textos)


def test_sin_nota_de_revestimiento_el_faldon_alto_se_conserva():
    r = _isla([{"tipo": "faldon", "largo": [0.97], "alto": 0.78, "lado": "frente"}], ["LATERAL de mármol"])
    assert len(_tramos(r)[0]["frentin"]) == 1


def test_hay_revestimiento_detecta_las_variantes():
    from app.modules.quote_engine.scanned_plan_pieces import hay_revestimiento
    assert hay_revestimiento(["Revestimiento similmadera"])
    assert hay_revestimiento(["revestimiento simil madera"])
    assert hay_revestimiento(["Símil madera"])
    assert not hay_revestimiento(["LATERAL de mármol", "Zócalo 0,05"])
    assert not hay_revestimiento(None)


def test_con_revestimiento_un_faldon_bajo_o_un_lateral_se_conserva():
    r = _isla([
        {"tipo": "faldon", "largo": [0.97], "alto": 0.10, "lado": "frente"},
        {"tipo": "faldon", "largo": [0.71], "alto": 0.90, "lado": "pata"},
    ], NOTAS_REV + ["Faldón 0,10"])
    assert len(_tramos(r)[0]["frentin"]) == 2


def test_con_revestimiento_un_faldon_alto_sin_lado_se_descarta():
    r = _isla([{"tipo": "faldon", "largo": [0.97], "alto": 0.78}], NOTAS_REV)
    assert _tramos(r)[0]["frentin"] == []


def test_alto_no_leido_inverosimil_se_descarta():
    # Un zócalo/faldón de 60 cm de alto sin respaldo en lo leído no entra.
    r = _con_extras([{"tipo": "zocalo", "largo": [1.65], "alto": 0.55},
                     {"tipo": "faldon", "largo": [1.59], "alto": 0.78},
                     {"tipo": "alzada", "largo": [0.60], "alto": 5.0},
                     {"tipo": "alzada", "largo": [0.60], "alto": 0.005}], notas=SOLO_NOMBRES)
    t = _tramos(r)[0]
    # el zócalo cae al alto por defecto marcado; faldón y alzadas se descartan
    assert [z["alto_m"] for z in t["zocalos"]] == [0.05] and t["frentin"] == []


def test_alzada_con_alto_no_leido_pero_razonable_se_conserva_marcada():
    r = _con_extras([{"tipo": "alzada", "largo": [0.60], "alto": 0.33}], notas=SOLO_NOMBRES)
    z = _tramos(r)[0]["zocalos"][0]
    assert z["alto_m"] == 0.33 and "no figura" in z["unanchored_reason"]


def test_extras_repetidos_no_se_duplican():
    e = {"tipo": "zocalo", "largo": [1.65], "alto": 0.10}
    assert len(_tramos(_con_extras([e, dict(e)]))[0]["zocalos"]) == 1


def test_dos_zocalos_iguales_en_lados_distintos_se_conservan():
    e1 = {"tipo": "zocalo", "largo": [1.65], "alto": 0.10, "lado": "cabecera izquierda"}
    e2 = {"tipo": "zocalo", "largo": [1.65], "alto": 0.10, "lado": "cabecera derecha"}
    assert len(_tramos(_con_extras([e1, e2]))[0]["zocalos"]) == 2

# ── Pata de la L sin cota propia: queda en blanco con aviso ─────────────────
def test_pata_sin_cota_queda_en_blanco_con_aviso_falta_cota():
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [
        {"largo": [2.16], "ancho": [0.55]},
        {"largo": [], "ancho": [0.55]},
    ]}]}
    r = build_dual_result(data, [2.16, 1.54, 0.55])
    t = _tramos(r)
    assert t[1]["largo_m"]["valor"] is None and t[1]["largo_m"]["status"] == "DUDOSO"
    assert t[1]["m2"]["valor"] is None
    textos = [a["texto"] for a in r["sectores"][0]["ambiguedades"]]
    assert any("falta la cota del largo" in x for x in textos)


def test_prompt_prohibe_restar_cotas_de_otro_eje():
    from app.modules.quote_engine.scanned_plan_pieces import _PROMPT
    assert "mismo eje" in _PROMPT and "dejá su \"largo\" vacío" in _PROMPT


def test_pata_en_blanco_no_se_completa_con_los_m2_impresos():
    data = {"mesadas": [{"nombre": "Cocina", "superficie_impresa_m2": 2.17, "tramos": [
        {"largo": [2.16], "ancho": [0.55]},
        {"largo": [], "ancho": [0.55]},
    ]}]}
    r = build_dual_result(data, [2.16, 1.54, 0.55, 0.99], [2.17])
    t = _tramos(r)
    assert len(t) == 2 and t[1]["largo_m"]["valor"] is None


def test_cota_chica_sin_zocalo_armado_avisa_en_vez_de_callar():
    cotas = [*COTAS, 0.05]
    r = build_dual_result(REAL, cotas)
    textos = [a["texto"] for a in r["sectores"][0]["ambiguedades"]]
    assert any("0.05" in t and "zócalos dibujados" in t for t in textos)


def test_cota_chica_con_zocalo_armado_no_avisa():
    cotas = [*COTAS, 0.05, 1.36]
    data = {"mesadas": [{**REAL["mesadas"][0], "extras": [
        {"tipo": "zocalo", "largo": [1.36], "alto": None, "tramo": 1, "lado": "trasero"}]}]}
    r = build_dual_result(data, cotas, None, SOLO_NOMBRES)
    assert len(_tramos(r)[0]["zocalos"]) == 1
    assert not any("zócalos dibujados" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_sin_cotas_chicas_no_hay_aviso():
    r = build_dual_result(REAL, COTAS)
    assert not any("zócalos dibujados" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_prompt_pide_buscar_barras_finas_y_las_cotas_chicas():
    from app.modules.quote_engine.scanned_plan_pieces import _PROMPT, hint_barras_finas
    assert "barra fina" in _PROMPT and "{finas}" in _PROMPT
    assert "0.05" in hint_barras_finas([1.0, 0.05]) and hint_barras_finas([1.0, 0.6]) == ""


def test_prompt_se_formatea_con_y_sin_cotas_chicas():
    from app.modules.quote_engine.scanned_plan_pieces import _PROMPT, hint_barras_finas
    for cotas in ([1.0, 0.6], [1.0, 0.05]):
        out = _PROMPT.format(cotas="1.00", areas="(ninguna)", notas="(ninguno)", finas=hint_barras_finas(cotas))
        assert "{finas}" not in out


def test_faldon_armado_no_dispara_el_aviso_de_zocalos():
    data = {"mesadas": [{**REAL["mesadas"][0], "extras": [
        {"tipo": "faldon", "largo": [1.36], "alto": 0.05, "tramo": 1}]}]}
    r = build_dual_result(data, [*COTAS, 0.05], None, SOLO_NOMBRES)
    assert not any("zócalos dibujados" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


# ── Zócalo de largo = espesor (caso foto de CAD) ────────────────────────────
def test_prompt_pide_alto_del_lateral_de_isla():
    from app.modules.quote_engine.scanned_plan_pieces import _PROMPT
    assert "vista lateral de la isla" in _PROMPT and "no lo dejes con" in _PROMPT


def test_zocalo_corto_pero_real_no_se_descarta():
    r = build_dual_result({"mesadas": [{"nombre": "Baño", "tramos": [{"largo": [0.62], "ancho": [0.62]}],
        "extras": [{"tipo": "zocalo", "largo": [0.62], "alto": 0.05}]}]}, [0.62, 0.05], None, SOLO_NOMBRES)
    assert [i["ml"] for i in _tramos(r)[0]["zocalos"]] == [0.62]


# ── Respaldo por texto del plano (caso ECIC: extras inferidos del dibujo) ───
def test_extra_sin_texto_del_plano_que_lo_nombre_se_descarta():
    r = _con_extras([{"tipo": "alzada", "largo": [2.31], "alto": 0.60}], notas=["Bacha de pegar", "Anafe a gas"])
    assert _tramos(r)[0]["zocalos"] == []
    assert any("ningún texto del plano" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_sin_textos_transcriptos_entra_el_zocalo_dibujado_pero_no_la_alzada():
    r = _con_extras([{"tipo": "zocalo", "largo": [1.65], "alto": 0.10},
                     {"tipo": "alzada", "largo": [0.60], "alto": 0.60}], notas=[])
    z = _tramos(r)[0]["zocalos"]
    assert [x["tipo"] for x in z] == ["zocalo"]


def test_alzada_con_alto_de_zocalo_se_reclasifica_y_avisa():
    r = _con_extras([{"tipo": "alzada", "largo": [1.16], "alto": 0.07}], notas=["ALZADA", "Zócalo 7 cm"])
    z = _tramos(r)[0]["zocalos"][0]
    assert z["tipo"] == "zocalo" and z["alto_m"] == 0.07
    assert "alto es de zócalo" in z["unanchored_reason"]


def test_alzada_de_verdad_sigue_siendo_alzada():
    r = _con_extras([{"tipo": "alzada", "largo": [0.60], "alto": 0.65}], notas=["ALZADA"])
    assert _tramos(r)[0]["zocalos"][0]["tipo"] == "alzada"


def test_zocalo_dibujado_sin_rotulo_ni_texto_entra_con_5cm_para_verificar():
    # Regla de Javi 03/12 (revierte #666): barra dibujada sin texto = zócalo de 5 cm, VERIFICAR.
    r = _con_extras([{"tipo": "zocalo", "largo": [1.65], "alto": None}], notas=[])
    z = _tramos(r)[0]["zocalos"]
    assert len(z) == 1 and z[0]["ml"] == 4.37 and z[0]["alto_m"] == 0.05
    assert z[0]["status"] == "UNANCHORED" and "por defecto" in z[0]["unanchored_reason"]


def _l_con_extras(extras):
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [
        {"largo": [2.16], "ancho": [0.60]}, {"largo": [1.50], "ancho": [0.60]}], "extras": extras}]}
    return build_dual_result(data, [2.16, 1.50, 0.60, 0.05], None, SOLO_NOMBRES)


def test_prompt_pide_el_lado_del_zocalo_y_no_el_largo():
    from app.modules.quote_engine.scanned_plan_pieces import _PROMPT
    assert "Recorré los 4 lados" in _PROMPT
    assert '"trasero" | "cabecera"' in _PROMPT
    assert 'NO pongas "largo"' in _PROMPT
    assert "Nunca agregues zócalo en un lado libre" in _PROMPT


def test_l_con_barra_en_varios_lados_suma_todos_los_zocalos():
    r = _l_con_extras([
        {"tipo": "zocalo", "lado": "trasero", "alto": None, "tramo": 1},
        {"tipo": "zocalo", "lado": "cabecera", "alto": None, "tramo": 1},
        {"tipo": "zocalo", "lado": "trasero", "alto": None, "tramo": 2},
    ])
    zs = [z for t in _tramos(r) for z in t["zocalos"]]
    assert round(sum(z["ml"] for z in zs), 2) == 4.26
    assert all(z["alto_m"] == 0.05 and z["status"] == "UNANCHORED" for z in zs)
    assert not any("un solo zócalo" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


def test_l_con_un_solo_zocalo_avisa_que_pueden_faltar_lados():
    r = _l_con_extras([{"tipo": "zocalo", "largo": [2.16], "alto": None, "tramo": 1}])
    assert any("un solo zócalo" in a["texto"] for a in r["sectores"][0]["ambiguedades"])


# ── Caso Silvina: la pata sin cota llegó como «55 × 0» (profundidad en el lugar del largo) ──
def test_pata_con_solo_la_profundidad_en_el_largo_se_invierte_y_queda_en_blanco():
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [
        {"largo": [2.16], "ancho": [0.55]},
        {"largo": [0.55], "ancho": []},
    ]}]}
    r = build_dual_result(data, [2.16, 1.54, 0.55])
    t = _tramos(r)
    assert t[1]["largo_m"]["valor"] is None and t[1]["ancho_m"]["valor"] == 0.55
    assert t[1]["m2"]["valor"] is None
    textos = [a["texto"] for a in r["sectores"][0]["ambiguedades"]]
    assert any("profundidad de las otras patas" in x for x in textos)


def test_pata_con_largo_propio_y_sin_ancho_no_se_invierte():
    data = {"mesadas": [{"nombre": "Cocina", "tramos": [
        {"largo": [2.16], "ancho": [0.55]},
        {"largo": [1.54], "ancho": []},
    ]}]}
    t = _tramos(build_dual_result(data, [2.16, 1.54, 0.55]))
    assert t[1]["largo_m"]["valor"] == 1.54 and t[1]["ancho_m"]["valor"] is None


# ── Silvina (presupuesto real 6088): zócalos dibujados sin texto y brazo sin cota ──
SILVINA_COTAS = [2.16, 1.54, 0.55, 1.44, 0.62, 0.99, 0.71, 0.90, 1.01, 0.05]
SILVINA = {"mesadas": [
    {"nombre": "Cocina (L)", "con_pileta": True, "tramos": [
        {"largo": [2.16], "ancho": [0.55]}, {"largo": [], "ancho": [0.55]}],
     "extras": [{"tipo": "zocalo", "largo": [2.16], "alto": None, "tramo": 1, "lado": "brazo vertical"},
                {"tipo": "zocalo", "largo": [0.55], "alto": None, "tramo": 1, "lado": "cabecera brazo vertical"},
                {"tipo": "zocalo", "largo": [], "alto": None, "tramo": 2, "lado": "brazo horizontal"},
                {"tipo": "zocalo", "largo": [0.55], "alto": None, "tramo": 2, "lado": "cabecera brazo horizontal"}]},
    {"nombre": "Lavadero", "con_pileta": True, "tramos": [{"largo": [1.44], "ancho": [0.62]}],
     "extras": [{"tipo": "zocalo", "largo": [1.44], "alto": None, "tramo": 1, "lado": "trasero"},
                {"tipo": "zocalo", "largo": [0.62], "alto": None, "tramo": 1, "lado": "lateral"}]},
]}


def test_silvina_zocalos_dibujados_sin_texto_entran_con_5cm():
    r = build_dual_result(SILVINA, SILVINA_COTAS, None, ["COTIZAR EN:", "opción 1: PURASTONE PRIMA"])
    zs = [z for t in _tramos(r) for z in t["zocalos"]]
    assert len(zs) == 6 and all(z["alto_m"] == 0.05 for z in zs)
    assert sorted(z["ml"] for z in zs) == [0.0, 0.55, 0.55, 0.62, 1.44, 2.16]
    sin_largo = [z for z in zs if z["ml"] == 0.0][0]
    assert sin_largo["m2"] == 0 and "completá el largo" in sin_largo["unanchored_reason"]


def test_silvina_brazo_sin_cota_avisa_que_va_sin_la_esquina():
    r = build_dual_result(SILVINA, SILVINA_COTAS)
    textos = [a["texto"] for a in r["sectores"][0]["ambiguedades"]]
    assert any("tramo 2" in x and "sin la esquina" in x and "0.55" in x for x in textos)


def test_tramo_unico_sin_largo_no_habla_de_esquina():
    data = {"mesadas": [{"nombre": "Isla", "tramos": [{"largo": [], "ancho": [0.71]}]}]}
    textos = [a["texto"] for a in build_dual_result(data, [0.71])["sectores"][0]["ambiguedades"]]
    assert any("falta la cota del largo" in x for x in textos)
    assert not any("esquina" in x for x in textos)


def test_params_de_modelo_4x_usa_temperatura_0_y_5x_no():
    from app.modules.quote_engine.scanned_plan_pieces import params_de_modelo
    assert params_de_modelo("claude-sonnet-4-6") == {"model": "claude-sonnet-4-6", "max_tokens": 2000, "temperature": 0}
    p = params_de_modelo("claude-sonnet-5-5")
    assert "temperature" not in p and p["max_tokens"] >= 16000


def test_la_respuesta_ignora_bloques_de_pensamiento(monkeypatch):
    import asyncio
    import anthropic
    from types import SimpleNamespace
    from app.modules.quote_engine import scanned_plan_pieces as spp

    data = '{"mesadas": [{"nombre": "Mesada", "tramos": [{"largo": [2.16], "ancho": [0.6]}]}], "extras": []}'
    resp = SimpleNamespace(content=[SimpleNamespace(type="thinking", text=None, thinking=""),
                                    SimpleNamespace(type="text", text=data)])
    pedido = {}

    class _Msgs:
        async def create(self, **kw):
            pedido.update(kw)
            return resp

    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda **_: SimpleNamespace(messages=_Msgs()))
    debug: dict = {}
    r = asyncio.run(spp.propose_pieces(b"x", [2.16, 0.6], [], debug=debug, model="claude-sonnet-5-5"))
    assert "error" not in debug and r is not None
    assert "temperature" not in pedido


def test_alto_de_zocalo_por_defecto_sale_de_la_config(monkeypatch):
    import app.core.company_config as cc
    monkeypatch.setattr(cc, "get", lambda path, default=None: 0.07 if path == "measurements.default_zocalo_height" else default)
    r = _con_extras([{"tipo": "zocalo", "largo": [1.65], "alto": None}], notas=SOLO_NOMBRES)
    z = _tramos(r)[0]["zocalos"][0]
    assert z["alto_m"] == 0.07 and "0.07" in z["unanchored_reason"]
