"""Motor del vigía (puro): cada regla adentro / en el borde / afuera, y sus excepciones."""
from app.modules.quote_engine.vigia import ReglasVigia, alertas_calculo, alertas_despiece, metricas_despiece

RANGOS = {"cocina": (1.5, 8.0, 5.5), "bano": (0.2, 2.5, 2.2), "isla": (0.8, 4.0, 3.5), "quincho": (0.5, 6.0, 4.5)}
PLACAS = {"estandar": {"largo": 3.0, "ancho": 1.4}, "especial": {"largo": 3.2, "ancho": 1.6}}
MAPA = {"silestone": "estandar", "dekton": "especial"}


def reglas(**kw) -> ReglasVigia:
    base = dict(activo=True, rango_ambiente=RANGOS.get, prof=(0.20, 1.40),
                sin_control=["alzada", "frentin", "faldón", "pata", "zócalo"], placa_natural=(2.90, 1.70),
                tolerancia_pct=15.0, dos_tramos_desde=3.0, placas=PLACAS, mapa_placas=MAPA)
    base.update(kw)
    return ReglasVigia(**base)


def dr(*tramos, tipo="cocina"):
    return {"sectores": [{"id": "s1", "tipo": tipo, "tramos": [
        {"id": f"t{i}", "descripcion": d, "largo_m": {"valor": l}, "ancho_m": {"valor": a}, "quantity": q, "zocalos": [{"largo_m": 9}]}
        for i, (d, l, a, q) in enumerate(tramos, 1)]}]}


def codigos(al):
    return [a["codigo"] for a in al]


def desp(d, material="Dekton Kreta", edificio=False, cfg=None):
    return alertas_despiece(d, material, edificio, cfg or reglas())


# ── métricas ──
def test_metricas_suma_por_ambiente_sin_zocalos_y_con_cantidad():
    d = {"sectores": [
        {"tipo": "Cocina", "tramos": [{"id": "a", "descripcion": "M", "largo_m": {"valor": 2}, "ancho_m": {"valor": 0.6}, "quantity": 2}]},
        {"tipo": "Vanitory", "tramos": [{"id": "b", "descripcion": "V", "largo_m": 1.0, "ancho_m": 0.5}]}]}
    m = metricas_despiece(d)
    assert round(m["m2_por_ambiente"]["cocina"], 2) == 2.4 and round(m["m2_por_ambiente"]["bano"], 2) == 0.5
    assert [p["ambiente"] for p in m["piezas"]] == ["cocina", "bano"]


# ── AMBIENTE_M2 ──
def test_m2_adentro_borde_y_afuera():
    assert "AMBIENTE_M2" not in codigos(desp(dr(("Mesada", 2.5, 0.6, 1))))            # 1,5 justo: borde mínimo
    assert "AMBIENTE_M2" not in codigos(desp(dr(("Mesada", 2.0, 0.6, 1), ("Otra", 2.0, 0.6, 1))))   # 2,4 adentro
    assert "AMBIENTE_M2" in codigos(desp(dr(("Mesada", 2.0, 0.6, 1))))                  # 1,2 abajo
    assert "AMBIENTE_M2" not in codigos(desp(dr(("Mesada", 3.2, 0.5, 5))))              # 8,0 justo: borde máximo
    a = [x for x in desp(dr(("Mesada", 3.2, 0.5, 5), ("Otra", 0.1, 0.1, 1))) if x["codigo"] == "AMBIENTE_M2"]
    assert a and a[0]["texto"] == "Revisá: la cocina dio 8,01 m²; lo normal es entre 1,50 y 8,00 m²."


def test_m2_texto_cocina_14():
    a = desp(dr(("Mesada", 3.5, 0.5, 8)))
    m2 = [x for x in a if x["codigo"] == "AMBIENTE_M2"][0]
    assert m2["texto"] == "Revisá: la cocina dio 14,00 m²; lo normal es entre 1,50 y 8,00 m²."
    assert m2["ambiente"] == "cocina" and m2["pieza_id"] is None


def test_edificio_de_40_m2_sin_aviso_de_m2():
    d = dr(("Mesada", 3.0, 0.5, 27))   # 40,5 m²
    assert "AMBIENTE_M2" in codigos(desp(d, edificio=False))
    assert "AMBIENTE_M2" not in codigos(desp(d, edificio=True))


def test_ambiente_sin_rango_no_avisa_m2():
    assert "AMBIENTE_M2" not in codigos(desp(dr(("Mesada", 1.0, 0.5, 100), tipo="oficina")))


# ── LARGO_PIEZA ──
def test_largo_borde_y_afuera():
    assert "LARGO_PIEZA" not in codigos(desp(dr(("Vanitory", 2.2, 0.5, 1), tipo="baño"), edificio=True))
    a = [x for x in desp(dr(("Vanitory", 3.0, 0.5, 1), tipo="baño"), edificio=True) if x["codigo"] == "LARGO_PIEZA"]
    assert a[0]["texto"] == "Revisá: “Vanitory” mide 3,00 m de largo; en baño lo normal es hasta 2,20 m."
    assert a[0]["pieza_id"] == "t1"


# ── PROFUNDIDAD ──
def test_profundidad_borde_y_afuera():
    assert "PROFUNDIDAD" not in codigos(desp(dr(("Mesada", 2.0, 0.20, 3), ("M2", 2.0, 1.40, 1))))
    a = [x for x in desp(dr(("Mesada", 2.0, 2.0, 1))) if x["codigo"] == "PROFUNDIDAD"]
    assert a[0]["texto"] == "Revisá: “Mesada” tiene 2,00 m de profundidad; lo normal es entre 0,20 y 1,40 m."
    assert "PROFUNDIDAD" in codigos(desp(dr(("Mesada", 2.0, 0.19, 1))))


def test_profundidad_exceptua_alzada_y_pata_con_acentos_y_mayusculas():
    d = dr(("ALZADA", 2.0, 0.10, 1), ("Pata de isla", 0.9, 0.05, 2), ("Faldón", 2.0, 0.1, 1), ("Zócalo", 2.0, 0.07, 1))
    assert "PROFUNDIDAD" not in codigos(desp(d))


# ── PLACA ──
def test_placa_sintetica_no_entra_en_ninguna_orientacion():
    a = [x for x in desp(dr(("Isla", 3.4, 1.7, 1), tipo="isla"), edificio=True) if x["codigo"] == "PLACA"]
    assert a[0]["texto"] == "Revisá: “Isla” (3,40 × 1,70 m) no entra en una placa de Dekton Kreta (3,20 × 1,60 m)."


def test_placa_entra_en_orientacion_girada_y_en_el_borde():
    assert "PLACA" not in codigos(desp(dr(("Isla", 1.6, 3.2, 1)), edificio=True, cfg=reglas(prof=(0.2, 5))))
    assert "PLACA" not in codigos(desp(dr(("Isla", 3.2, 1.6, 1)), edificio=True, cfg=reglas(prof=(0.2, 5))))


def test_placa_dos_tramos_no_avisa_por_largo_pero_si_por_profundidad_o_doble():
    assert "PLACA" not in codigos(desp(dr(("Mesada", 4.0, 0.6, 1))))                      # 4 m ≥ 3 → 2 tramos
    assert "PLACA" in codigos(desp(dr(("Mesada", 4.0, 0.6, 1)), edificio=True))            # edificio: no se parte
    assert "PLACA" in codigos(desp(dr(("Mesada", 4.0, 1.7, 1)), cfg=reglas(prof=(0.2, 5))))  # el ancho no entra
    assert "PLACA" not in codigos(desp(dr(("Mesada", 6.4, 0.6, 1)), cfg=reglas(rango_ambiente=lambda k: None)))   # justo 2 × 3,2
    assert "PLACA" in codigos(desp(dr(("Mesada", 6.5, 0.6, 1)), cfg=reglas(rango_ambiente=lambda k: None)))


def test_piedra_natural_usa_placa_natural():
    a = [x for x in desp(dr(("Isla", 3.0, 1.0, 1)), material="Granito Gris Mara", edificio=True) if x["codigo"] == "PLACA"]
    assert a and "(2,90 × 1,70 m)" in a[0]["texto"]
    assert not [x for x in desp(dr(("Isla", 2.9, 1.7, 1)), material="Granito Gris Mara", edificio=True, cfg=reglas(prof=(0.2, 5))) if x["codigo"] == "PLACA"]


def test_sin_material_no_avisa_placa():
    assert "PLACA" not in codigos(alertas_despiece(dr(("Isla", 9.0, 1.0, 1)), None, True, reglas()))


# ── apagado y medidas raras ──
def test_activo_false_apaga_todo():
    assert desp(dr(("Mesada", 3.5, 3.0, 8)), cfg=reglas(activo=False)) == []
    assert alertas_calculo({"material_price_unit": 9999}, 100, reglas(activo=False)) == []


def test_medidas_none_o_cero_no_rompen():
    d = {"sectores": [{"tipo": "cocina", "tramos": [
        {"id": "a", "descripcion": None, "largo_m": None, "ancho_m": {"valor": 0.6}},
        {"id": "b", "descripcion": "x", "largo_m": {"valor": None}, "ancho_m": {"valor": 0}},
        {"id": "c", "largo_m": 0, "ancho_m": 0}, "basura", {}]}, None, {"tramos": None}]}
    assert desp(d) == []
    assert desp(None) == [] and desp({}) == [] and alertas_calculo(None, None, reglas()) == []
    assert metricas_despiece(d)["piezas"] == []


# ── PRECIO_CATALOGO ──
def test_precio_vs_catalogo():
    bd = lambda p, m="USD": {"material_price_unit": p, "material_currency": m}
    assert alertas_calculo(bd(782), 680, reglas()) == []                                     # +15,0 %: borde
    assert alertas_calculo(bd(578), 680, reglas()) == []                                     # -15,0 %
    a = alertas_calculo(bd(950), 680, reglas())
    assert a[0]["codigo"] == "PRECIO_CATALOGO"
    assert a[0]["texto"] == "Revisá: el material está a USD 950/m², 40 % más que en el catálogo (USD 680/m²)."
    assert "menos" in alertas_calculo(bd(400), 680, reglas())[0]["texto"]
    ars = alertas_calculo(bd(1500000, "ARS"), 1000000, reglas())[0]["texto"]
    assert "ARS 1.500.000/m²" in ars and "50 % más" in ars and "(ARS 1.000.000/m²)" in ars
    assert alertas_calculo(bd(950), None, reglas()) == [] and alertas_calculo({}, 680, reglas()) == []
    assert alertas_calculo(bd(0), 680, reglas()) == []


def test_sin_cfg_lee_la_config_de_la_empresa():
    a = alertas_despiece(dr(("Mesada", 3.5, 0.5, 8)), "Silestone Blanco", False)
    assert "AMBIENTE_M2" in codigos(a)
    assert alertas_calculo({"material_price_unit": 950, "material_currency": "USD"}, 680)[0]["codigo"] == "PRECIO_CATALOGO"
