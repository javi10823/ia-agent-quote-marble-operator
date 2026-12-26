"""Caso 2 (bug #1): el modelo inventa un vanitory que el brief no mide; el pedido no se cotiza hasta que el operador lo cargue."""
from tests.golden import flujo as F
from tests.golden.esperados import caso2 as E
from tests.golden.procedencia import piezas_guardadas
from tests.pedido_fixtures import releer


async def _armar(client, golden, monkeypatch):
    c = golden("caso2")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF)
    return c, raiz, await F.pedido(client, raiz)


async def test_el_vanitory_inventado_no_se_cotiza_y_la_medida_del_operador_lo_destraba(client, golden, mundo, monkeypatch, db_engine):
    c, raiz, ped = await _armar(client, golden, monkeypatch)
    # el modelo SÍ contestó un vanitory (si no, el test no probaría nada)
    assert any("vanitory" in json_.lower() and "0.5" in json_ for json_ in [str(e["respuesta"]) for e in c.entradas.values()])
    amb = {e["clave"]: e for e in ped["ambientes"]}
    assert list(amb) == ["cocina", "bano"]
    assert amb["bano"]["piezas"] and all(p["falta_medida"] for p in amb["bano"]["piezas"])
    assert all(p.get("largo_m") is None and p.get("ancho_m") is None for p in amb["bano"]["piezas"])
    ids = F.letras(ped)
    bano_id = next(p["id"] for p in amb["bano"]["presupuestos"])
    bd = await F.bd_de(db_engine, bano_id)
    # un solo presupuesto lleva cocina y baño (mismo material): solo la mesada de la cocina quedó guardada
    assert sorted(piezas_guardadas(bd)) == sorted([("Mesada cocina", "largo", 2.6, "texto"), ("Mesada cocina", "ancho", 0.6, "texto")])

    # no se puede confirmar: faltante del baño, nada se guarda, nada se calcula
    r = await F.confirmar_paso2(client, raiz, E.PASO2, E.DATOS)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pedido_incompleto"
    faltas = r.json()["detail"]["faltantes"]
    # (el faltante viene rotulado con el ambiente del presupuesto, «cocina»: el baño comparte presupuesto)
    assert [(f["code"], f["quote_id"]) for f in faltas] == [("falta_medida", bano_id)], faltas
    for qid in ids.values():
        q = await releer(db_engine, qid)
        assert not q.total_ars and not q.total_usd and "total_ars" not in (q.quote_breakdown or {})
    # el cassette no tiene NINGUNA vuelta del agente: no hubo cálculo posible
    assert not [e for e in c.entradas.values() if e["operacion"] == "agent.stream_chat"]

    # el operador carga la medida: 1200 × 550 mm → 1,20 × 0,55, fuente «operador»
    r = await client.post(f"/api/quotes/{raiz}/pedido/ambientes/bano/medidas", json={"descripcion": "Vanitory", "largo_mm": 1200, "ancho_mm": 550})
    assert r.status_code == 200, r.text
    bd = await F.bd_de(db_engine, bano_id)
    assert sorted(g for g in piezas_guardadas(bd) if g[0] == "Vanitory") == [("Vanitory", "ancho", 0.55, "operador"), ("Vanitory", "largo", 1.2, "operador")]
    r = await F.confirmar_paso2(client, raiz, E.PASO2, E.DATOS)
    assert r.status_code == 200, r.text
