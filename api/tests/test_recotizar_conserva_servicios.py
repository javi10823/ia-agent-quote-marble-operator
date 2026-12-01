"""«Recotizar con otro material» conserva las tomas de corriente y el modelo de pileta.

Hallazgo de la revisión Opus del 01/12: con los datos del Silestone de referencia el recálculo daba
$914.145 en vez de $1.197.829 (se perdían la pileta Luxor S171 y las 2 tomas).
"""
from app.modules.quote_engine.recalc_options import carry_service_options


def _bd():
    return {
        "pileta": "empotrada_johnson",
        "sinks": [{"name": "PILETA JOHNSON LUXOR S171", "quantity": 1, "unit_price": 268048}],
        "mo_items": [
            {"description": "Agujero toma corriente", "quantity": 2},
            {"description": "Flete + toma medidas Funes", "quantity": 1},
        ],
    }


def test_conserva_tomas_cantidad_y_modelo_de_pileta():
    entrada = {"pileta": "empotrada_johnson"}
    carry_service_options(_bd(), entrada)
    assert entrada["tomas_qty"] == 2
    assert entrada["pileta_qty"] == 1
    assert entrada["pileta_sku"] == "PILETA JOHNSON LUXOR S171"


def test_no_pisa_lo_que_ya_viene_en_la_entrada():
    entrada = {"pileta": "empotrada_johnson", "pileta_sku": "OTRA", "pileta_qty": 3, "tomas_qty": 5}
    carry_service_options(_bd(), entrada)
    assert (entrada["pileta_sku"], entrada["pileta_qty"], entrada["tomas_qty"]) == ("OTRA", 3, 5)


def test_sin_pileta_no_inventa_nada():
    entrada = {}
    carry_service_options({"mo_items": []}, entrada)
    assert entrada == {}
