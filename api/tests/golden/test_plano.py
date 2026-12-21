"""P1: un pedido que entra con PLANO (imagen) y cómo lo ve `GET /pedido`.

La pantalla nueva por ambiente es la de siempre (decisión del dueño): un pedido con plano tiene que ir a ella. El PNG es
chico, armado en memoria con Pillow; el modelo es el cassette escrito a mano (orientación, cotas, despiece)."""
import io

from PIL import Image, ImageDraw

from tests.golden import flujo as F
from tests.golden.conftest import leer_sse

BRIEF = "Cliente: Cliente Prueba · Plazo: 30 días\ncocina en silestone blanco norte, en rosario"


def _png() -> bytes:
    im = Image.new("RGB", (240, 160), "white")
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


async def test_p1_hoy_un_pedido_con_plano_cae_en_la_vista_vieja(client, golden, mundo, monkeypatch, db_engine, documentos):
    """MIDE LO QUE PASA HOY (hueco conocido): el pedido con plano NO escribe `bd["ambiente"]`, así que `GET /pedido` responde
    la vista «vieja». Cuando se arregle, este test debe cambiar A PROPÓSITO a «nueva» con ambiente (ver el commit del arreglo)."""
    qid = await _subir_plano(client, golden, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    assert await F.pedido(client, qid) == {"vista": "vieja"}
    assert "ambiente" not in bd
