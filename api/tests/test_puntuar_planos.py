import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import puntuar_planos as pp  # noqa: E402

ESP = {"m2_mesadas": 4.0, "zocalo_ml": 5.0, "tramos_en_blanco": 0, "faldones": 0}
BIEN = {"m2_mesadas": 4.0, "zocalo_ml": 5.0, "tramos_en_blanco": 0, "faldones": 0}


def test_perfecto_da_100():
    assert pp.puntuar_corrida(BIEN, ESP)["caso"] == 1.0


def test_m2_error_chico_no_castiga_y_grande_si():
    assert pp.puntaje_m2(4.05, 4.0) == 1.0
    assert pp.puntaje_m2(4.7, 4.0) == 0.0


def test_inventar_tramo_en_blanco_vale_cero():
    assert pp.puntaje_blanco(0, 1) == 0.0
    assert pp.puntaje_blanco(1, 0) == 0.5


def test_vara_dudosa_saca_la_dimension_y_reescala():
    esp = {**ESP, "vara": {"zocalo": "dudosa"}}
    m = {**BIEN, "zocalo_ml": 0.0}
    r = pp.puntuar_corrida(m, esp)
    assert r["dims"]["zocalo"] is None and r["caso"] == 1.0
    assert pp.puntuar_corrida(m, esp, incluir_dudosos=True)["caso"] < 1.0


def test_piezas_intercambia_largo_ancho_y_penaliza_de_mas():
    exp = [{"l": 2.0, "a": 0.6, "cant": 1}]
    assert pp.puntaje_piezas([{"l": 0.6, "a": 2.0}], exp) == 1.0
    assert pp.puntaje_piezas([{"l": 2.0, "a": 0.6}, {"l": 1, "a": 1}], exp) == 2 / 3


def test_servicios_sin_calculo_es_sin_medicion_no_cero():
    esp = {**ESP, "servicios": [{"servicio": "flete", "cantidad": 1}]}
    assert pp.puntuar_corrida(BIEN, esp, mo_items=[])["servicios"] is None
    assert pp.puntaje_servicios(esp, [{"description": "Flete", "quantity": 1}]) == 1.0
    assert pp.puntaje_servicios(esp, [{"description": "Flete", "quantity": 2}]) == 0.5


def test_servicio_no_cobrado_que_aparece_cuenta_doble():
    esp = {"servicios": [{"servicio": "flete", "cantidad": 1}], "servicios_no_cobrados": ["anafe"]}
    mo = [{"description": "Flete", "quantity": 1}, {"description": "Anafe", "quantity": 1}]
    assert pp.puntaje_servicios(esp, mo) == 1 / 3


def test_peso_servicios_proporcional_a_cobertura():
    assert pp.peso_servicios(3) == 0.3 * 3 / 8
    assert pp.peso_servicios(12) == 0.3


def test_regresion_solo_si_baja_mucho_y_sale_de_la_franja():
    base = {"c": {"media": 0.9, "min": 0.85, "max": 0.95, "estabilidad": 0.8}}
    ok = {"c": {"media": 0.86, "min": 0.8, "max": 0.9, "estabilidad": 0.8}}
    mal = {"c": {"media": 0.7, "min": 0.7, "max": 0.7, "estabilidad": 1.0}}
    assert pp.regresiones(ok, base) == []
    assert len(pp.regresiones(mal, base)) == 1


def test_base_estable_cualquier_baja_es_regresion():
    base = {"c": {"media": 1.0, "min": 1.0, "max": 1.0, "estabilidad": 1.0}}
    assert len(pp.regresiones({"c": {"media": 0.98, "min": 0.98, "max": 0.98, "estabilidad": 1.0}}, base)) == 1


def test_corrida_fallida_vale_cero_y_baja_la_media():
    ok = pp.puntuar_corrida(BIEN, ESP)
    r = pp.agregar_caso([ok, pp.corrida_fallida()])
    assert r["media"] == 0.5 and r["fallas"] == 1


def test_tolerancia_de_un_cm_no_falla_por_redondeo_flotante():
    assert pp.puntaje_piezas([{"l": 1.04, "a": 0.45}], [{"l": 1.04, "a": 0.44, "cant": 1}]) == 1.0


def test_fuera_de_plano_se_descuenta_de_lo_esperado():
    esp = {"m2_mesadas": 4.12, "zocalo_ml": 6.4, "tramos_en_blanco": 0,
           "fuera_de_plano": {"m2": 0.12, "zocalo_ml": 1.4}}
    leido = {"m2_mesadas": 4.0, "zocalo_ml": 5.0, "tramos_en_blanco": 0, "faldones": 0}
    assert pp.dibujado(esp, "zocalo_ml", "zocalo_ml") == 5.0
    assert pp.puntuar_corrida(leido, esp)["caso"] == 1.0
    # sin el campo, el mismo plano leído perfecto castiga de más
    sin = {k: v for k, v in esp.items() if k != "fuera_de_plano"}
    assert pp.puntuar_corrida(leido, sin)["caso"] < 1.0
