"""Caso 7 (G7): «cocina … en silestone blanco norte o granito negro brasil» = DOS presupuestos de la misma cocina.

Cada opción es un presupuesto distinto, con su propio flete y sus propios servicios (decisión del dueño). Todo el recorrido
del operador por la API real; lo único falso es el modelo (cassette escrito a mano). Esperados en esperados/caso7.py."""
import copy

import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso7 as E
from tests.golden.procedencia import piezas_guardadas


async def correr_caso7(client, golden, mundo, monkeypatch):
    """Devuelve (raiz, {letra: id}, pedido)."""
    golden("caso7")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF)
    ped = await F.pedido(client, raiz)
    ids = F.letras(ped)
    r = await F.confirmar_paso2(client, raiz, E.PASO2)
    assert r.status_code == 200, r.text
    orden = [p["id"] for p in r.json()["presupuestos"]]
    await F.confirmar_contexto(client, orden)
    await F.calcular(client, orden)
    return raiz, ids, ped


async def test_g7_una_cocina_dos_opciones_cada_una_con_su_flete_y_sus_servicios(client, golden, mundo, monkeypatch, db_engine):
    raiz, ids, ped = await correr_caso7(client, golden, mundo, monkeypatch)

    # un solo ambiente, dos presupuestos (uno por material), mismas piezas
    assert [e["clave"] for e in ped["ambientes"]] == ["cocina"] and sorted(ids) == ["A", "B"]
    assert {p["letra"]: p["material"] for p in ped["ambientes"][0]["presupuestos"]} == {
        "A": "Silestone Blanco Norte", "B": "Granito Negro Brasil Extra"}
    bds = {letra: await F.bd_de(db_engine, qid) for letra, qid in ids.items()}
    assert sorted(piezas_guardadas(bds["A"])) == sorted(piezas_guardadas(bds["B"])) == sorted(
        [("Mesada cocina", "largo", 2.6, "texto"), ("Mesada cocina", "ancho", 0.6, "texto")])

    calcs = {letra: await F.calculo(client, qid) for letra, qid in ids.items()}
    for letra in "AB":
        c, bd = calcs[letra], bds[letra]
        # 1,56 m² en las dos
        assert bd["material_m2"] == pytest.approx(E.M2)
        assert F.linea(c, "Colocación")["qty"] == pytest.approx(E.M2) and F.linea(c, "Colocación")["total"] == 93811
        # el Paso 2 (pileta empotrada + anafe) quedó aplicado a LAS DOS: uno de cada
        assert (F.linea(c, "pegado pileta")["qty"], F.linea(c, "pegado pileta")["unitPrice"]) == (1, 65147)
        assert (F.linea(c, "anafe")["qty"], F.linea(c, "anafe")["unitPrice"]) == (1, 43097)
        assert bd["pileta_qty"] == 1 and bd["anafe_qty"] == 1
        # el flete va en LAS DOS (cada opción es un presupuesto aparte), sin la nota «el flete va en el principal»
        assert F.linea(c, "Flete")["total"] == 52000, letra
        assert not (bd.get("dual_read_result") or {}).get("flete_en_principal"), letra
        # total en pesos
        assert sum(x["total"] for x in c["lines"] if x["currency"] == "ARS") == E.TOTAL_ARS
    mat_a, mat_b = F.linea(calcs["A"], "SILESTONE"), F.linea(calcs["B"], "GRANITO")
    assert (mat_a["qty"], mat_a["unitPrice"], mat_a["total"]) == (pytest.approx(E.M2), 519, E.TOTAL_USD["A"])
    assert (mat_b["qty"], mat_b["unitPrice"], mat_b["total"]) == (pytest.approx(E.M2), 275, E.TOTAL_USD["B"])
    assert F.linea(calcs["A"], "GRANITO") is None and F.linea(calcs["B"], "SILESTONE") is None

    # B: Negro Brasil nunca tiene merma
    assert calcs["B"]["merma"]["status"] == "na" and "nunca merma" in calcs["B"]["merma"]["chipLabel"]
    assert bds["B"]["merma"]["aplica"] is False and bds["B"]["sobrante_m2"] == 0


async def test_g7_recalcular_una_opcion_no_toca_a_la_otra(client, golden, mundo, monkeypatch, db_engine):
    _raiz, ids, _ped = await correr_caso7(client, golden, mundo, monkeypatch)
    b_antes = await F.calculo(client, ids["B"])
    bd_b_antes = copy.deepcopy(await F.bd_de(db_engine, ids["B"]))

    r = await client.patch(f"/api/quotes/{ids['A']}/options", json={"pileta_qty": 2})
    assert r.status_code == 200, r.text
    a = await F.calculo(client, ids["A"])
    assert F.linea(a, "pegado pileta")["qty"] == 2 and F.linea(a, "pegado pileta")["total"] == 130294    # 2 × 65.147
    assert F.linea(a, "Flete")["total"] == 52000

    # B quedó exactamente igual (cálculo que ve la pantalla y desglose guardado)
    assert await F.calculo(client, ids["B"]) == b_antes
    assert await F.bd_de(db_engine, ids["B"]) == bd_b_antes
    assert F.linea(b_antes, "pegado pileta")["qty"] == 1
