"""Caso 6 (bug #7): cambiar una opción (anafe) recalcula SIN pisar los datos del pedido.

Sobre el caso 1 ya calculado: PATCH /options {"anafe": false} y de vuelta a true. Las relaciones se derivan a mano:
sin anafe desaparece esa línea y el total baja exactamente lo que valía; m², pileta y regrueso no cambian; ambiente,
plazo, localidad y obra se leen igual en una sesión nueva; con anafe de nuevo el total es el del primer cálculo."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso1 as E1
from tests.golden.test_caso1 import PASO2
from tests.pedido_fixtures import releer

PRESERVADAS = ("ambiente", "plazo", "delivery_days", "localidad", "project", "project_source", "servicios_por_ambiente", "client_name")


async def _foto(db_engine, qid):
    q = await releer(db_engine, qid)
    return {"cols": (q.client_name, q.project, q.localidad, q.material), "bd": {k: q.quote_breakdown.get(k) for k in PRESERVADAS}}


def _num(texto):
    return int(texto.replace("$", "").replace(".", "").split(",")[0])


async def test_cambiar_el_anafe_y_volver_no_pisa_los_datos_del_pedido(client, golden, mundo, monkeypatch, db_engine):
    golden("lectura1", "caso1")
    _raiz, ids, _ped, _orden = await F.pedido_caso1(client, monkeypatch, PASO2, E1.BRIEF, calcular_antes=True)
    qid = ids["A"]
    c0, f0 = await F.calculo(client, qid), await _foto(db_engine, qid)
    assert F.linea(c0, "anafe")["total"] == 43097 and f0["bd"]["ambiente"]["clave"] == "cocina" and f0["bd"]["plazo"] == "30 días"

    r = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    assert r.status_code == 200, r.text
    c1, f1 = await F.calculo(client, qid), await _foto(db_engine, qid)
    assert F.linea(c1, "anafe") is None                                       # desaparece la línea
    for clave in ("SILESTONE", "Colocación", "pegado pileta", "regrueso"):     # lo demás, igual
        for campo in ("qty", "unitPrice", "total"):
            assert F.linea(c1, clave)[campo] == F.linea(c0, clave)[campo], (clave, campo)
    assert F.linea(c1, "SILESTONE")["qty"] == pytest.approx(3.82)
    assert _num(c0["totals"]["ars"]["value"]) - _num(c1["totals"]["ars"]["value"]) == F.linea(c0, "anafe")["total"]
    assert f1 == f0                                                           # ambiente, plazo, localidad y obra intactos

    r = await client.patch(f"/api/quotes/{qid}/options", json={"anafe": True})
    assert r.status_code == 200, r.text
    c2, f2 = await F.calculo(client, qid), await _foto(db_engine, qid)
    assert c2["totals"] == c0["totals"]                                       # el mismo total que el primer cálculo
    assert [(x["label"], x["qty"], x["total"]) for x in c2["lines"]] == [(x["label"], x["qty"], x["total"]) for x in c0["lines"]]
    assert f2 == f0
