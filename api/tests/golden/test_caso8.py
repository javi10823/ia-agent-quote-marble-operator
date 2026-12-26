"""Caso 8 (G8): seis ambientes en dos materiales (tres en Silestone, tres en Negro Brasil), cada renglón con su material.

Detecta servicios perdidos o duplicados cuando hay más de dos ambientes por material, el flete repetido y la merma mal
repartida. Todo el recorrido por la API real; el modelo es el cassette escrito a mano. Esperados en esperados/caso8.py."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso8 as E


async def correr_caso8(client, golden, mundo, monkeypatch):
    golden("caso8")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF)
    ped = await F.pedido(client, raiz)
    ids = F.letras(ped)
    r = await F.confirmar_paso2(client, raiz, E.PASO2)
    assert r.status_code == 200, r.text
    orden = [p["id"] for p in r.json()["presupuestos"]]
    await F.confirmar_contexto(client, orden)
    antes = {letra: await F.piezas(client, qid) for letra, qid in ids.items()}
    await F.calcular(client, orden)
    return raiz, ids, ped, antes


async def test_g8_seis_ambientes_en_dos_materiales(client, golden, mundo, monkeypatch, db_engine):
    raiz, ids, ped, antes = await correr_caso8(client, golden, mundo, monkeypatch)

    # seis ambientes en el orden del brief, un presupuesto por ambiente (letras A…F), el material de cada renglón
    assert [e["clave"] for e in ped["ambientes"]] == E.AMBIENTES
    assert sorted(ids) == list("ABCDEF") and [ids[l] for l in "ABCDEF"] == [e["presupuestos"][0]["id"] for e in ped["ambientes"]]
    mats = {p["letra"]: p["material"] for e in ped["ambientes"] for p in e["presupuestos"]}
    assert mats == {**dict.fromkeys("ABC", "Silestone Blanco Norte"), **dict.fromkeys("DEF", "Granito Negro Brasil Extra")}
    assert [e["etiqueta"] for e in ped["ambientes"]] == ["Cocina", "Isla", "Lavadero", "Baño", "Baño 2", "Baño 3"]

    calcs = {l: await F.calculo(client, qid) for l, qid in ids.items()}
    bds = {l: await F.bd_de(db_engine, qid) for l, qid in ids.items()}
    m2 = {"silestone": 0.0, "negro": 0.0}
    pegados = anafes = apoyos = fletes = 0
    for letra, (amb, m2_l, usd, peg, ana, apo, colocacion, sobrante) in E.POR_LETRA.items():
        c = calcs[letra]
        mat = F.linea(c, "SILESTONE" if letra in "ABC" else "GRANITO")
        assert mat["qty"] == pytest.approx(m2_l) and mat["total"] == usd, letra
        assert F.linea(c, "Colocación")["total"] == colocacion, letra
        # una sola pieza por presupuesto: Paso 2 contestó «No lleva» zócalo y borde
        assert len(antes[letra]) == 1 and not bds[letra].get("regrueso"), letra
        assert (F.linea(c, "pegado pileta") or {"qty": 0})["qty"] == peg, letra
        assert (F.linea(c, "anafe") or {"qty": 0})["qty"] == ana, letra
        assert (F.linea(c, "apoyo") or {"qty": 0})["qty"] == apo, letra
        sob = F.linea(c, "Sobrante")
        assert (sob["total"] if sob else None) == sobrante, letra
        pegados += peg
        anafes += ana
        apoyos += apo
        fletes += 1 if F.linea(c, "Flete") else 0
        m2["silestone" if letra in "ABC" else "negro"] += mat["qty"]
        if letra in "DEF":
            assert c["merma"]["status"] == "na" and "nunca merma" in c["merma"]["chipLabel"], letra   # Negro Brasil
    # totales de la obra: ni servicios perdidos ni duplicados
    assert m2["silestone"] == pytest.approx(4.28) and m2["negro"] == pytest.approx(1.29)
    assert (pegados, anafes, apoyos) == (2, 1, 3)
    # el flete se cobra UNA vez por obra: en el principal (A)
    assert fletes == 1 and F.linea(calcs["A"], "Flete")["total"] == E.FLETE
    for letra in "BCDEF":
        assert F.linea(calcs[letra], "Flete") is None, letra
