"""Caso 3 (bug #2): el operador reconfirma la cocina con borde «No lleva» y el regrueso viejo NO se cobra más.

Parte del estado del caso 1 (misma lectura del brief). 3a: ya calculado, el modelo recalcula bien. 3b: el modelo
desactualizado (3b, en test_caso3b.py) sigue pasando regrueso_ml 2,6: el Paso 2 manda."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso1 as E1
from tests.golden.procedencia import piezas_guardadas, verificar
from tests.pedido_fixtures import releer

PASO2 = [{"clave": "cocina", "respuestas": F.RESP_PASO2_COCINA},
         {"clave": "isla", "respuestas": F.RESP_PASO2_ISLA},
         {"clave": "bano", "respuestas": F.RESP_PASO2_BANO}]
PASO2_SIN_BORDE = [{"clave": "cocina", "respuestas": {**F.RESP_PASO2_COCINA, "borde": "No lleva"}}, *PASO2[1:]]
FILAS_SIN_BORDE = [f for f in E1.FILAS if f[5] != "paso2:borde"]


def _hay_regrueso(bd):
    return any(p[0].startswith("Regrueso") for p in piezas_guardadas(bd))


async def test_3a_reconfirmar_sin_borde_saca_el_regrueso_del_despiece_y_del_calculo(client, golden, mundo, monkeypatch, db_engine):
    golden("lectura1", "caso1", "caso3a")
    raiz, ids, _ped, orden = await F.pedido_caso1(client, monkeypatch, PASO2, E1.BRIEF, calcular_antes=True)
    a0 = await F.calculo(client, ids["A"])
    assert F.linea(a0, "regrueso")["qty"] == pytest.approx(2.6)          # punto de partida: el caso 1

    r = await F.confirmar_paso2(client, raiz, PASO2_SIN_BORDE)
    assert r.status_code == 200, r.text
    bd = await F.bd_de(db_engine, ids["A"])
    assert not _hay_regrueso(bd) and not any(p[0] == "regrueso" for p in await F.piezas(client, ids["A"]))
    assert bd["regrueso"] is False and "regrueso_ml" not in bd
    assert not any(z.get("origen") == "paso2:borde" for s in bd["dual_read_result"]["sectores"] for t in s["tramos"] for z in t["regrueso"])
    paso2 = {x["clave"]: x["respuestas"] for x in PASO2_SIN_BORDE}
    assert verificar(E1.BRIEF, FILAS_SIN_BORDE, {"A": bd, "B": await F.bd_de(db_engine, ids["B"])}, paso2) == []

    await F.confirmar_contexto(client, [ids["A"]])
    await F.calcular(client, [ids["A"]])
    a1 = await F.calculo(client, ids["A"])
    assert F.linea(a1, "regrueso") is None                                  # ninguna línea de regrueso
    # m² a mano: 1,56 + 2,00 + 0,13 (zócalo) = 3,69 (sin el 0,13 del regrueso); la colocación va sobre el total
    assert F.linea(a1, "SILESTONE")["qty"] == pytest.approx(3.69) and F.linea(a1, "Colocación")["qty"] == pytest.approx(3.69)
    # relación: lo que bajó el total es la línea de regrueso + la colocación de los 0,13 m² que ya no están
    antes, ahora = a0["totals"]["ars"]["value"], a1["totals"]["ars"]["value"]
    quitado = F.linea(a0, "regrueso")["total"] + (F.linea(a0, "Colocación")["total"] - F.linea(a1, "Colocación")["total"])
    num = lambda t: int(t.replace("$", "").replace(".", "").split(",")[0])  # noqa: E731
    assert num(antes) - num(ahora) == quitado
    bd = await F.bd_de(db_engine, ids["A"])
    assert bd["regrueso"] is False and not bd.get("regrueso_ml")
