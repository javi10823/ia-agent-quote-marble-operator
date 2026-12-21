"""P1: un pedido que entra con PLANO (imagen) y cómo lo ve `GET /pedido`.

La pantalla nueva por ambiente es la de siempre (decisión del dueño): un pedido con plano tiene que ir a ella. El PNG es
chico, armado en memoria con Pillow; el modelo es el cassette escrito a mano (orientación, cotas, despiece)."""
import io

from PIL import Image, ImageDraw

from tests.golden import flujo as F
from tests.golden.conftest import leer_sse

BRIEF = "Cliente: Cliente Prueba · Plazo: 30 días\ncocina en silestone blanco norte, en rosario"


def _png() -> bytes:
    im = Image.new("RGB", (246, 160), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 220, 80], outline="black")
    d.text((60, 90), "2.60 x 0.60", fill="black")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


async def _subir_plano(client, golden, monkeypatch):
    golden("plano1")
    F.zona_con_flete(monkeypatch)
    qid = (await client.post("/api/quotes")).json()["id"]
    r = await client.post(f"/api/quotes/{qid}/chat", data={"message": BRIEF}, files=[("plan_files", ("plano.png", _png(), "image/png"))])
    assert r.status_code == 200, r.text
    assert "error" not in [e.get("type") for e in leer_sse(r.text)]
    return qid


async def test_p1_el_plano_se_lee_y_queda_el_despiece_guardado(client, golden, mundo, monkeypatch, db_engine, documentos):
    qid = await _subir_plano(client, golden, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    (sector,) = bd["dual_read_result"]["sectores"]
    (tramo,) = sector["tramos"]
    assert (tramo["largo_m"]["valor"], tramo["ancho_m"]["valor"]) == (2.6, 0.6)      # lo que dijo el cassette: la lectura llegó


async def test_p1_un_pedido_con_plano_va_a_la_pantalla_nueva(client, golden, mundo, monkeypatch, db_engine, documentos):
    """Antes de este arreglo `GET /pedido` respondía `{"vista": "vieja"}` y el pedido no tenía `bd["ambiente"]` (lo medía la
    versión anterior de este test). Ahora: un ambiente, un presupuesto A con las dudas de la cocina, y el Paso 2 se confirma."""
    qid = await _subir_plano(client, golden, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    assert bd["ambiente"] == {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 0}
    ped = await F.pedido(client, qid)
    assert ped["vista"] == "nueva" and ped["raiz_id"] == qid
    (amb,) = ped["ambientes"]
    assert amb["clave"] == "cocina" and [d["id"] for d in amb["dudas"]] == ["cocina.pileta", "cocina.zocalo", "cocina.anafe", "cocina.borde"]
    assert [(p["descripcion"], p["largo_m"], p["ancho_m"]) for p in amb["piezas"]] == [("Mesada 1", 2.6, 0.6)]
    assert [(p["letra"], p["material"]) for p in amb["presupuestos"]] == [("A", "Silestone Blanco Norte")]
    assert ped["datos"]["cliente"] == "Cliente Prueba" and ped["datos"]["localidad"] == "Rosario"
    r = await F.confirmar_paso2(client, qid, [{"clave": "cocina", "respuestas": F.RESP_PASO2_COCINA}])
    assert r.status_code == 200, r.text


async def test_p1_hoy_el_pedido_con_plano_no_trae_el_plazo_y_la_obra_lleva_el_material(client, golden, mundo, monkeypatch, db_engine, documentos):
    """MIDE LO QUE PASA HOY (no se arregla acá: es otra parte del camino del plano). El brief dice «Plazo: 30 días» y
    «en rosario»; en la pantalla nueva el plazo queda vacío y la obra sale «cliente - material», no «cliente - localidad»
    como en un pedido de texto (compará con caso1). Cuando se arregle, este test cambia a propósito."""
    qid = await _subir_plano(client, golden, monkeypatch)
    datos = (await F.pedido(client, qid))["datos"]
    assert datos["plazo"] is None
    assert datos["obra"]["valor"] == "Cliente Prueba - Silestone Blanco Norte"


async def test_p1_con_la_vista_por_ambientes_apagada_el_plano_sigue_con_la_pantalla_de_siempre(client, golden, mundo, monkeypatch, db_engine, documentos):
    """La llave `contexto_por_ambiente.vista_por_ambientes` manda también con plano: apagada, el pedido no nace con ambiente."""
    from app.modules.quote_engine import context_requirements as cr

    monkeypatch.setattr(cr, "vista_por_ambientes_activa", lambda: False)
    qid = await _subir_plano(client, golden, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    assert not bd.get("ambiente")
    assert (await F.pedido(client, qid))["vista"] == "vieja"
