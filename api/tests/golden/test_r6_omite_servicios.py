"""R6: el modelo omite el zócalo o el regrueso al calcular; manda el despiece confirmado."""
import pytest

from tests.golden import flujo as F
from tests.golden.limite_comun import hasta_el_calculo, sin_importe
from tests.golden.procedencia import piezas_guardadas


async def test_r6_el_modelo_omite_zocalo_y_regrueso_el_calculo_los_toma_del_despiece_confirmado(client, golden, mundo, monkeypatch, db_engine):
    """El modelo manda solo la mesada y regrueso=false. El operador confirmó zócalo 5 cm y regrueso: el cálculo usa el
    despiece confirmado. m² a mano: 2,60×0,60 (1,56) + zócalo 2,60×0,05 (0,13) + regrueso 2,60×0,05 (0,13) = 1,82."""
    _raiz, qid, _c = await hasta_el_calculo(client, golden, monkeypatch, "r6")
    despiece = await F.piezas(client, qid)
    assert sorted(despiece) == sorted([("encimera", "Mesada cocina", 2.6, 0.6), ("zocalo", "Zócalo trasero", 2.6, 0.05),
                                       ("regrueso", "Regrueso frente", 2.6, 0.05)])
    await F.chat(client, qid, "[DUAL_READ_CONFIRMED]{}")
    a = await F.calculo(client, qid)
    assert F.linea(a, "GRANITO")["qty"] == pytest.approx(1.82)
    assert F.linea(a, "Colocación")["qty"] == pytest.approx(1.82)
    assert F.linea(a, "regrueso")["qty"] == pytest.approx(2.6)
    bd = await F.bd_de(db_engine, qid)
    assert [(p["description"], p["largo"], p["dim2"]) for p in bd["piece_details"]] == [("Mesada cocina", 2.6, 0.6), ("Zócalo trasero", 2.6, 0.05)]
    assert bd["regrueso"] is True and bd["regrueso_ml"] == 2.6
