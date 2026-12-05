import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from app.modules.quote_engine.notas_servicios import decodificar_cid, servicios_desde_notas  # noqa: E402
from comparar_servicios import comparar  # noqa: E402

DUAL = {"sectores": [{"tramos": [{"descripcion": "Mesada cocina"}, {"descripcion": "Mesada baño principal"},
                                  {"descripcion": "Mesada toilette"}, {"descripcion": "Frentín baño"}]}]}


def test_decodifica_cid_de_autocad():
    assert decodificar_cid("(cid:38)(cid:50)(cid:38)(cid:44)(cid:49)(cid:36)") == "COCINA"
    assert decodificar_cid("BA(cid:102)O") == "BAÑO"
    assert decodificar_cid("(cid:1)") == "(cid:1)"  # no decodifica lo que no es seguro


def test_apoyo_en_cada_bano_y_buna_sin_corte45():
    notas = ["MESADA BAÑO. SOLO PERFORACION PARA EMBUDO BACHA APOYO.", "BUÑA 1CM."]
    assert servicios_desde_notas(notas, DUAL) == {"buna": True, "faldon_recto": True, "pileta_apoyo_extra": 2}


def test_sin_notas_no_agrega_nada():
    assert servicios_desde_notas([], DUAL) == {}
    assert servicios_desde_notas(["ZOCALO 5 CM"], DUAL) == {}


def test_calculador_cobra_buna_apoyo_y_no_corte45():
    from app.modules.quote_engine.calculator import calculate_quote
    inp = {"client_name": "x", "project": "x", "material": "Purastone Blanco Caña", "localidad": "Rosario",
           "plazo": "20 días", "colocacion": True, "pileta": "empotrada_cliente", "pileta_qty": 1,
           "frentin": True, "frentin_ml": 1.4, "buna": True, "faldon_recto": True, "pileta_apoyo_extra": 2,
           "pieces": [{"description": "Mesada cocina", "largo": 3.12, "prof": 0.62},
                      {"description": "Frentín toilette", "largo": 1.4, "alto": 0.2},
                      {"description": "Mesada toilette", "largo": 1.4, "prof": 0.31}]}
    d = {i["description"]: i["quantity"] for i in calculate_quote(inp)["mo_items"]}
    assert d.get("Buña") == 1.4 and d.get("Agujero pileta apoyo") == 2 and "Corte 45" not in d
    inp.update({"buna": False, "faldon_recto": False})
    assert "Corte 45" in {i["description"] for i in calculate_quote(inp)["mo_items"]}


def test_comparar_suma_lineas_partidas_y_tolera_2_por_ciento_en_m2():
    esp = {"servicios": [{"servicio": "colocacion", "cantidad": 3.27}]}
    mo = [{"description": "Colocación cocina", "quantity": 1.9}, {"description": "Colocación baño", "quantity": 1.34}]
    assert comparar(esp, mo) == []
    esp2 = {"servicios": [{"servicio": "colocacion", "cantidad": 7.03}, {"servicio": "colocacion", "cantidad": 3.43}]}
    assert comparar(esp2, [{"description": "Colocación", "quantity": 7.03}, {"description": "Colocación", "quantity": 3.43}]) == []


def test_colocacion_una_sola_linea_con_el_total_aunque_haya_varios_ambientes():
    from app.modules.quote_engine.calculator import calculate_quote
    inp = {"client_name": "x", "project": "x", "material": "Purastone Blanco Caña", "localidad": "Rosario",
           "plazo": "20 días", "colocacion": True,
           "pieces": [{"description": "Mesada cocina", "largo": 3.12, "prof": 0.62},
                      {"description": "Mesada baño principal", "largo": 1.65, "prof": 0.38},
                      {"description": "Mesada toilette", "largo": 1.4, "prof": 0.31}]}
    r = calculate_quote(inp)
    colocs = [i for i in r["mo_items"] if i["description"].startswith("Colocación")]
    assert len(colocs) == 1 and abs(colocs[0]["quantity"] - r["material_m2"]) < 0.011


def test_esquina_por_cotas_suma_la_esquina_cuando_el_largo_libre_cierra_con_una_cota():
    from app.modules.quote_engine.scanned_plan_pieces import _esquina_por_cotas, largo_de_lado

    def tramo(l, a):
        return {"largo_m": {"valor": l}, "ancho_m": {"valor": a}}

    # U de c02: patas 4,37 / 1,05 / 1,39 con profundidad 0,60; 1,05 + 0,60 = 1,65 es cota del plano
    propios = [tramo(4.37, 0.6), tramo(1.05, 0.7), tramo(1.39, 0.6)]
    _esquina_por_cotas(propios, [4.37, 1.65, 1.99, 0.6, 0.7])
    assert largo_de_lado(propios[1], "trasero") == 1.65
    # sin cota que cierre no se toca nada
    otros = [tramo(2.0, 0.6), tramo(1.0, 0.6)]
    _esquina_por_cotas(otros, [2.0, 1.0, 0.6])
    assert not otros[1].get("_esquina_m")
    # la primera pata nunca recibe esquina
    assert not propios[0].get("_esquina_m")


def test_cabecera_duplicada_de_la_esquina_se_saca():
    from app.modules.quote_engine.scanned_plan_pieces import _sin_cabecera_duplicada

    t1 = {"zocalos": [{"_clase": "cabecera", "ml": 0.6}, {"_clase": "trasero", "ml": 4.37}]}
    t2 = {"_esquina_m": 0.6, "_esquina_auto": True, "zocalos": []}
    _sin_cabecera_duplicada([t1, t2])
    assert [z["_clase"] for z in t1["zocalos"]] == ["trasero"]
    # si la esquina no la puso la regla (la declaró el modelo con "menos") no se toca
    t1 = {"zocalos": [{"_clase": "cabecera", "ml": 0.6}]}
    _sin_cabecera_duplicada([t1, {"_esquina_m": 0.6, "zocalos": []}])
    assert len(t1["zocalos"]) == 1


def test_aviso_cuando_hay_mas_tipos_de_apoyo_que_mesadas():
    from app.modules.quote_engine.cotas_extractor import PREFIJO_APOYO, rotulos_de_apoyo
    from app.modules.quote_engine.scanned_plan_pieces import build_dual_result

    class Pagina:
        def extract_text(self):
            return "Colocación sobre ménsulas\nColocación sobre mueble\nbajo mesada\nOtro texto"

    rot = rotulos_de_apoyo(Pagina())
    assert rot == [PREFIJO_APOYO + "Colocación sobre ménsulas", PREFIJO_APOYO + "Colocación sobre mueble"]

    una = {"mesadas": [{"nombre": "Mesada 1", "tramos": [{"largo": [1.0], "ancho": [0.4]}]}]}
    r = build_dual_result(una, [1.0, 0.4], [], rot)
    textos = [a["texto"] for a in r["sectores"][0]["ambiguedades"]]
    assert any("puede faltar una mesada" in t for t in textos)

    dos = {"mesadas": [{"nombre": "Mesada 1", "tramos": [{"largo": [1.0], "ancho": [0.4]}]},
                       {"nombre": "Mesada 2", "tramos": [{"largo": [0.65], "ancho": [0.6]}]}]}
    r = build_dual_result(dos, [1.0, 0.4, 0.65, 0.6], [], rot)
    assert not any("puede faltar" in a["texto"] for a in r["sectores"][0]["ambiguedades"])
    assert rotulos_de_apoyo(type("P", (), {"extract_text": lambda self: "Solo una: Colocación sobre ménsulas"})()) \
        == [PREFIJO_APOYO + "Solo una: Colocación sobre ménsulas"]
