import io
from PIL import Image, ImageDraw
from tests.golden import flujo as F
from tests.golden.conftest import leer_sse

def _png():
    im = Image.new("RGB", (240, 160), "white")
    d = ImageDraw.Draw(im); d.rectangle([20, 20, 220, 80], outline="black"); d.text((60, 90), "2.60 x 0.60", fill="black")
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()

async def test_x(client, golden, mundo, monkeypatch, db_engine, tmp_path):
    golden("plano1")
    F.zona_con_flete(monkeypatch)
    qid = (await client.post("/api/quotes")).json()["id"]
    r = await client.post(f"/api/quotes/{qid}/chat", data={"message": "Cliente: Cliente Prueba · Plazo: 30 días\ncocina en silestone blanco norte, en rosario"},
                          files=[("plan_files", ("plano.png", _png(), "image/png"))])
    print("STATUS", r.status_code, [e.get("type") for e in leer_sse(r.text)][:20])
    j = await F.pedido(client, qid)
    print("PEDIDO", j)
    bd = await F.bd_de(db_engine, qid)
    print("BD", sorted(bd), bd.get("ambiente"))
