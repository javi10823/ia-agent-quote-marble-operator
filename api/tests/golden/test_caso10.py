"""Caso 10 (G10): isla «en el mismo material que la cocina» y lavadero «igual que la cocina»; baño en otro material.

Un solo presupuesto A con tres ambientes (cocina, isla, lavadero) y otro B con el baño. Los servicios se cuentan por ambiente
(Paso 2): 2 piletas empotradas (cocina y lavadero) y 1 anafe en A; 1 agujero de apoyo en B. Esperados en esperados/caso10.py."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso10 as E


async def correr_caso10(client, golden, mundo, monkeypatch):
    golden("caso10")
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


async def test_g10_el_mismo_material_agrupa_los_ambientes_y_cada_servicio_se_cuenta_por_ambiente(client, golden, mundo, monkeypatch, db_engine):
    _raiz, ids, ped = await correr_caso10(client, golden, mundo, monkeypatch)

    # cuatro ambientes en el orden del brief; cocina, isla y lavadero comparten el presupuesto A; el baño es B
    assert [e["clave"] for e in ped["ambientes"]] == ["cocina", "isla", "lavadero", "bano"]
    assert [[p["letra"] for p in e["presupuestos"]] for e in ped["ambientes"]] == [["A"], ["A"], ["A"], ["B"]]
    assert sorted(ids) == ["A", "B"]
    assert ped["ambientes"][3]["presupuestos"][0]["material"] == "Granito Negro Brasil Extra"
    assert ped["ambientes"][2]["presupuestos"][0]["material"] == "Silestone Blanco Norte"

    a, b = await F.calculo(client, ids["A"]), await F.calculo(client, ids["B"])
    bd_a, bd_b = await F.bd_de(db_engine, ids["A"]), await F.bd_de(db_engine, ids["B"])

    # A: 4,28 m² (1,56 + 2,00 + 0,72), servicios por ambiente: 2 pegados, 1 anafe; el flete va en A
    assert F.linea(a, "SILESTONE")["qty"] == pytest.approx(4.28) and F.linea(a, "SILESTONE")["total"] == 2221
    assert bd_a["material_m2"] == pytest.approx(4.28)
    assert (F.linea(a, "pegado pileta")["qty"], F.linea(a, "pegado pileta")["total"]) == (2, 130294)
    assert (F.linea(a, "anafe")["qty"], F.linea(a, "anafe")["total"]) == (1, 43097)
    assert F.linea(a, "Colocación")["qty"] == pytest.approx(4.28) and F.linea(a, "Colocación")["total"] == 257378
    assert F.linea(a, "Flete")["total"] == 52000
    assert F.linea(a, "apoyo") is None
    sob = F.linea(a, "Sobrante")
    assert sob["qty"] == pytest.approx(1.01) and sob["total"] == 524      # ver la suposición en esperados/caso10.py
    assert bd_a["pileta_qty"] == 2 and bd_a["anafe_qty"] == 1

    # B: solo el baño, con SU material, su agujero de apoyo y sin flete (una vez por obra)
    assert F.linea(b, "GRANITO")["qty"] == pytest.approx(0.6) and F.linea(b, "GRANITO")["total"] == 165
    assert (F.linea(b, "apoyo")["qty"], F.linea(b, "apoyo")["total"]) == (1, 43097)
    assert F.linea(b, "pegado pileta") is None and F.linea(b, "anafe") is None and F.linea(b, "Flete") is None
    assert F.linea(b, "Colocación")["total"] == 60135
    assert b["merma"]["status"] == "na" and "nunca merma" in b["merma"]["chipLabel"]
