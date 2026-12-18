"""Caso 1 (bugs #5 reparto por material, #6 plazo, #3 obra): cocina + isla en Silestone y baño en Negro Brasil.

Todo el recorrido del operador por la API real (brief, Paso 2, confirmar contexto, confirmar medidas, cálculo, recarga);
lo único falso es el modelo (cassette escrito a mano). Los esperados están en esperados/caso1.py, derivados a mano."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso1 as E
from tests.golden.procedencia import verificar

PASO2 = [{"clave": "cocina", "respuestas": F.RESP_PASO2_COCINA},
         {"clave": "isla", "respuestas": F.RESP_PASO2_ISLA},
         {"clave": "bano", "respuestas": F.RESP_PASO2_BANO}]


async def correr_caso1(client, golden, mundo, monkeypatch):
    """Devuelve (raiz, {letra: id}, pedido, despiece_antes_del_calculo)."""
    golden("lectura1", "caso1")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF)
    ped = await F.pedido(client, raiz)
    ids = F.letras(ped)
    r = await F.confirmar_paso2(client, raiz, PASO2)
    assert r.status_code == 200, r.text
    orden = [p["id"] for p in r.json()["presupuestos"]]
    await F.confirmar_contexto(client, orden)
    antes = {letra: await F.piezas(client, qid) for letra, qid in ids.items()}
    await F.calcular(client, orden)
    return raiz, ids, ped, antes


async def test_caso1_cocina_isla_y_bano_de_punta_a_punta(client, golden, mundo, monkeypatch, db_engine):
    raiz, ids, ped, antes = await correr_caso1(client, golden, mundo, monkeypatch)

    # ── el pedido (#5): UN ambiente por cada cosa que el brief nombra, el baño con SU material ──
    assert ped["vista"] == "nueva"
    assert [e["clave"] for e in ped["ambientes"]] == ["cocina", "isla", "bano"]
    assert sorted(ids) == ["A", "B"]
    assert ped["datos"]["localidad"] == "Rosario" and ped["datos"]["plazo"] == "30 días"
    assert ped["datos"]["cliente"] == "Cliente Prueba"
    mats = {p["letra"]: p["material"] for e in ped["ambientes"] for p in e["presupuestos"]}
    assert mats == {"A": "Silestone Blanco Norte", "B": "Granito Negro Brasil"}

    # ── el despiece confirmado (Paso 2 aplicado) ──
    assert sorted(antes["A"]) == sorted([("encimera", "Mesada cocina", 2.6, 0.6), ("encimera", "Isla", 2.0, 1.0),
                                         ("zocalo", "Zócalo trasero", 2.6, 0.05), ("regrueso", "Regrueso frente", 2.6, 0.05)])
    assert antes["B"] == [("encimera", "Vanitory", 1.2, 0.5)]

    # ── de dónde salió cada medida guardada ──
    bds = {letra: await F.bd_de(db_engine, qid) for letra, qid in ids.items()}
    paso2 = {x["clave"]: x["respuestas"] for x in PASO2}
    assert verificar(E.BRIEF, E.FILAS, bds, paso2) == []

    # ── recarga en sesión nueva: obra, localidad y plazo (#3, #6) ──
    from tests.pedido_fixtures import releer

    for letra in ("A", "B"):
        q = await releer(db_engine, ids[letra])
        assert (q.client_name, q.project, q.localidad) == ("Cliente Prueba", "Cliente Prueba - Rosario", "Rosario"), letra
        assert q.quote_breakdown["delivery_days"] == "30 días" and q.quote_breakdown["plazo"] == "30 días", letra

    # ── cálculo de A: cantidades derivadas a mano (ver esperados/caso1.py) ──
    a = await F.calculo(client, ids["A"])
    assert F.linea(a, "SILESTONE")["qty"] == pytest.approx(3.82) and F.linea(a, "SILESTONE")["unitPrice"] == 519
    assert F.linea(a, "Colocación")["qty"] == pytest.approx(3.82) and F.linea(a, "Colocación")["unitPrice"] == 60135
    assert (F.linea(a, "pegado pileta")["qty"], F.linea(a, "pegado pileta")["unitPrice"]) == (1, 65147)
    assert (F.linea(a, "anafe")["qty"], F.linea(a, "anafe")["unitPrice"]) == (1, 43097)
    assert F.linea(a, "regrueso")["qty"] == pytest.approx(2.6) and F.linea(a, "regrueso")["unitPrice"] == 16710
    assert F.linea(a, "Flete")["total"] == 52000
    ba = bds["A"]
    # lo calculado = el despiece confirmado (mismo orden), sin la fila de regrueso (su m² va aparte, ver arriba)
    confirmado = [(rotulo, largo, dim) for tipo, rotulo, largo, dim in antes["A"] if tipo != "regrueso"]
    assert [(p["description"], p["largo"], p["dim2"]) for p in ba["piece_details"]] == confirmado
    assert sorted(confirmado) == sorted([("Mesada cocina", 2.6, 0.6), ("Isla", 2.0, 1.0), ("Zócalo trasero", 2.6, 0.05)])
    assert ba["regrueso"] is True and ba["regrueso_ml"] == 2.6 and ba["material_m2"] == pytest.approx(3.82)

    # ── cálculo de B: 0,60 m², agujero de apoyo, sin merma (Negro Brasil), flete solo en A ──
    b = await F.calculo(client, ids["B"])
    assert F.linea(b, "GRANITO")["qty"] == pytest.approx(0.6) and F.linea(b, "GRANITO")["unitPrice"] == 275
    assert F.linea(b, "GRANITO")["total"] == 165
    assert (F.linea(b, "apoyo")["qty"], F.linea(b, "apoyo")["unitPrice"]) == (1, 43097)
    assert F.linea(b, "Colocación")["qty"] == 1          # mínimo 1 m² (calculation-formulas.md:195)
    assert b["merma"]["status"] == "na" and "nunca merma" in b["merma"]["chipLabel"]
    assert F.linea(b, "Flete") is None and not any(x["section"] == "flete" for x in b["lines"])
    assert bds["B"]["regrueso"] is False and not bds["B"].get("anafe")
