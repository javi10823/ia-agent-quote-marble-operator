"""Caso 3b (bug #2, variante): el modelo desactualizado sigue pasando regrueso_ml 2,6 aunque el operador sacó el borde.

Parte del estado del caso 1 (misma lectura del brief) SIN calcular antes; el Paso 2 se reconfirma con borde «No lleva»."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso1 as E1
from tests.golden.test_caso3 import PASO2, PASO2_SIN_BORDE


async def test_3b_el_modelo_desactualizado_pasa_regrueso_y_igual_no_se_cobra(client, golden, mundo, monkeypatch, db_engine):
    golden("lectura1", "caso3b")
    raiz, ids, _ped, orden = await F.pedido_caso1(client, monkeypatch, PASO2, E1.BRIEF, calcular_antes=False)
    r = await F.confirmar_paso2(client, raiz, PASO2_SIN_BORDE)
    assert r.status_code == 200, r.text
    await F.confirmar_contexto(client, [ids["A"]])
    await F.calcular(client, [ids["A"]])        # el modelo (cassette) manda regrueso=true, regrueso_ml=2.6
    a = await F.calculo(client, ids["A"])
    assert F.linea(a, "regrueso") is None, "se cobró un regrueso que el operador sacó en el Paso 2"
    assert F.linea(a, "SILESTONE")["qty"] == pytest.approx(3.69)
    bd = await F.bd_de(db_engine, ids["A"])
    assert bd["regrueso"] is False and not bd.get("regrueso_ml")
