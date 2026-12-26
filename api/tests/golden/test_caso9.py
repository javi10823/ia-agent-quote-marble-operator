"""Caso 9 (G9): el modelo manda is_edificio=true. Solo vale si el operador dijo «edificio» (señal fuerte en el pedido)."""
from tests.golden import flujo as F
from tests.golden.esperados import caso5 as E5
from tests.golden.esperados import caso9 as E


async def _correr(client, brief, monkeypatch):
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, brief)
    qid = F.letras(await F.pedido(client, raiz))["A"]
    r = await F.confirmar_paso2(client, raiz, E5.PASO2)
    assert r.status_code == 200, r.text
    await F.confirmar_contexto(client, [qid])
    await F.calcular(client, [qid])
    return qid


def _mo(bd, texto):
    return next((m for m in bd["mo_items"] if texto.lower() in m["description"].lower()), None)


async def test_9a_con_la_palabra_edificio_del_operador_el_modelo_si_puede_marcarlo(client, golden, mundo, monkeypatch, db_engine):
    golden("caso9a")
    qid = await _correr(client, E5.BRIEF, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    assert bd["is_edificio"] is True
    assert _mo(bd, "Colocación") is None                                   # un edificio no lleva colocación
    assert (bd["pileta_qty"], bd["anafe_qty"]) == (12, 12)
    assert _mo(bd, "pegado pileta")["quantity"] == 12 and _mo(bd, "anafe")["quantity"] == 12
    from tests.evaluation import aprobados_motor as M

    fletes = M.cargar_config_congelada()["building"]["fletes_por_defecto"]
    assert _mo(bd, "Flete")["quantity"] == fletes and fletes > 1             # la cantidad sale de la config, no del código del test
    # MIDE LO QUE PASA HOY: la pantalla del cálculo todavía no muestra edificios (router.py: `is_edificio` → pending).
    r = await client.get(f"/api/quotes/{qid}/calculation")
    assert r.status_code == 200 and r.json()["status"] == "pending" and r.json()["lines"] == []


async def test_9b_sin_palabras_fuertes_el_edificio_del_modelo_no_se_acepta(client, golden, mundo, monkeypatch, db_engine):
    golden("caso9b")
    qid = await _correr(client, E.BRIEF_SIN_PALABRAS, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    assert bd["is_edificio"] is False
    assert _mo(bd, "Colocación") is not None                                # obra particular: sí lleva colocación
    assert _mo(bd, "Flete")["quantity"] == 1
    a = await F.calculo(client, qid)
    assert a["status"] != "pending" and F.linea(a, "Flete")["qty"] == 1
