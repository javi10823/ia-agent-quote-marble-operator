"""Piezas comunes de los tests R5–R7: brief mínimo, Paso 2 y el recorrido hasta antes del cálculo."""
from tests.golden import flujo as F
from tests.pedido_fixtures import releer

BRIEF = "Cliente: Cliente Prueba\ncocina 2,60 x 0,60 en granito gris mara, en rosario"
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}}]


async def sin_importe(db_engine, qid):
    q = await releer(db_engine, qid)
    assert not q.total_ars and not q.total_usd and "total_ars" not in (q.quote_breakdown or {})


async def hasta_el_calculo(client, golden, monkeypatch, cassette):
    """Brief → Paso 2 (cocina: empotrada, zócalo 5 cm, anafe, regrueso) → contexto confirmado. Devuelve (raiz, qid, cassette)."""
    c = golden("lectura_simple", cassette)
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, BRIEF)
    qid = F.letras(await F.pedido(client, raiz))["A"]
    r = await F.confirmar_paso2(client, raiz, PASO2, {"cliente": "Cliente Prueba"})
    assert r.status_code == 200, r.text
    await F.confirmar_contexto(client, [qid])
    return raiz, qid, c
