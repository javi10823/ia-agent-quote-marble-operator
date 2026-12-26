"""Export anonimizado de casos de la IA (PR 10). Sin tráfico real: base en memoria y archivos en tmp_path."""
import io
import json
import zipfile
from datetime import datetime, timezone

import pytest

from app.core.config import settings
from app.models.caso_ia import CasoIA
from app.modules.quote_engine import anonimizar
from app.modules.quote_engine.anonimizar import Contexto, anonimizar_texto, id_anonimo

QID = "quote-abc-12345-secreto"
NOMBRE = "Marcelo Pereyra Gutiérrez"
TEL = "341 555-1234"
MAIL = "marcelo.pereyra@ejemplo.com"


def _ctx(**kw):
    return Contexto(**kw)


# ───────────────────────── anonimizador (puro) ─────────────────────────

@pytest.mark.parametrize("texto,ausente", [
    ("llamar al 341 555-1234 mañana", "555-1234"),
    ("whatsapp +54 9 341 555 1234 por favor", "555 1234"),
    ("mandar a juan.perez@gmail.com el PDF", "juan.perez"),
    ("obra en Av. Pellegrini 1234, Rosario", "Pellegrini"),
    ("entregar en calle Mitre 55", "Mitre"),
    ("bv. Oroño 800", "Oroño"),
    ("Boulevard Rondeau 120", "Rondeau"),
    ("Avenida San Martín 2050", "San Martín"),
    ("tel 3415551234", "3415551234"),
])
def test_borra_datos_personales(texto, ausente):
    assert ausente not in anonimizar_texto(texto, _ctx())


def test_marcadores():
    out = anonimizar_texto("Tel 341 555-1234, mail a@b.com, Av. Pellegrini 1234", _ctx())
    assert "[TEL]" in out and "[MAIL]" in out and "[DIRECCION]" in out


@pytest.mark.parametrize("medida", ["3,05 x 0,62", "1500x620", "1500 x 620", "285cm", "2.40 m", "1.20 0.60 2.40"])
def test_no_toca_medidas(medida):
    assert anonimizar_texto(f"mesada {medida} con zócalo", _ctx()) == f"mesada {medida} con zócalo"


def test_cliente_obra_y_arquitecto():
    ctx = anonimizar.contexto_de({"nombre": NOMBRE, "proyecto": "Casa Los Aromos"}, QID, ["ARQ. NADIA"])
    out = anonimizar_texto("Marcelo Pereyra pidió con la arq. nadia la Casa Los Aromos; ref quote-abc-12345-secreto", ctx)
    assert "Pereyra" not in out and "Aromos" not in out and "nadia" not in out.lower() and QID not in out
    assert "[CLIENTE]" in out and "[OBRA]" in out and "[ARQ]" in out


def test_id_anonimo_estable_y_distinto_del_id():
    a, b = id_anonimo(QID, "k1"), id_anonimo(QID, "k1")
    assert a == b and len(a) == 12 and QID not in a
    assert id_anonimo(QID, "k2") != a and id_anonimo("otro", "k1") != a


def test_cliente_se_reemplaza_entero_y_archivos_sin_nombre_ni_ruta():
    datos = {"brief": "hola", "cliente": {"nombre": NOMBRE, "telefono": TEL, "email": MAIL, "localidad": "Funes", "proyecto": "X"},
             "archivos": [{"nombre": "Pereyra.pdf", "sha256": "ab12", "bytes": 5, "mime": "application/pdf",
                           "ruta": f"_casos/{QID}/ab12.pdf", "drive_file_id": "DRIVE1", "copiado": True}]}
    out = anonimizar.anonimizar_datos(datos, QID)
    assert out["cliente"] == {"nombre": "[CLIENTE]", "telefono": "[TEL]", "email": "[MAIL]",
                              "localidad": "[DIRECCION]", "proyecto": "[OBRA]"}
    s = json.dumps(out)
    assert "Pereyra" not in s and QID not in s and "DRIVE1" not in s
    assert out["archivos"][0]["sha256"] == "ab12" and out["archivos"][0]["ext"] == "pdf"


# ───────────────────────── endpoint ─────────────────────────

@pytest.fixture
def salida(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    return tmp_path


async def _sembrar(db_session, salida, qid=QID, creado=None):
    ruta = f"_casos/{qid}/ab12cd.pdf"
    (salida / "_casos" / qid).mkdir(parents=True, exist_ok=True)
    (salida / ruta).write_bytes(b"%PDF-1 plano")
    datos = {
        "brief": f"Cocina de {NOMBRE}, tel {TEL}, mail {MAIL}, Av. Pellegrini 1234, mesada 3,05 x 0,62",
        "despiece_final": {"sectores": [{"tramos": [{"largo_m": 3.05, "ancho_m": 0.62, "nota": f"para {NOMBRE}"}]}]},
        "cliente": {"nombre": NOMBRE, "telefono": TEL, "email": MAIL, "localidad": "Funes", "proyecto": "Casa Aromos"},
        "archivos": [{"nombre": f"plano {NOMBRE}.pdf", "sha256": "ab12cd", "bytes": 12, "mime": "application/pdf",
                      "ruta": ruta, "drive_file_id": "DRV9", "copiado": True}],
    }
    db_session.add(CasoIA(quote_id=qid, estado="verificado", version_esquema=1, datos=datos,
                          creado=creado or datetime(2026, 12, 5, 10, tzinfo=timezone.utc)))
    await db_session.commit()


def _zip(r):
    assert r.status_code == 200, r.text
    return zipfile.ZipFile(io.BytesIO(r.content))


def _todo(z):
    return b"".join(z.read(n) for n in z.namelist())


@pytest.mark.asyncio
async def test_el_zip_no_tiene_ni_cliente_ni_quote_id(client, db_session, salida):
    await _sembrar(db_session, salida)
    z = _zip(await client.get("/api/admin/casos/export?planos=si"))
    todo = _todo(z).decode("latin-1") + "\n".join(z.namelist())
    for prohibido in (QID, NOMBRE, "Pereyra", "555-1234", MAIL, "Pellegrini", "DRV9", "Aromos"):
        assert prohibido not in todo, prohibido
    linea = json.loads(z.read("casos.jsonl").decode().splitlines()[0])
    assert linea["version_esquema"] == 1 and linea["id"] == id_anonimo(QID, settings.SECRET_KEY)
    assert "3,05 x 0,62" in linea["datos"]["brief"]
    assert "LEEME.txt" in z.namelist() and f"planos/{linea['id']}/ab12cd.pdf" in z.namelist()


@pytest.mark.asyncio
async def test_planos_no_sin_carpeta_planos(client, db_session, salida):
    await _sembrar(db_session, salida)
    for url in ("/api/admin/casos/export", "/api/admin/casos/export?planos=no"):
        z = _zip(await client.get(url))
        assert not [n for n in z.namelist() if n.startswith("planos/")]


@pytest.mark.asyncio
async def test_id_estable_entre_dos_exports(client, db_session, salida):
    await _sembrar(db_session, salida)
    ids = [json.loads(_zip(await client.get("/api/admin/casos/export")).read("casos.jsonl"))["id"] for _ in range(2)]
    assert ids[0] == ids[1] != QID


@pytest.mark.asyncio
async def test_filtro_de_fechas_y_formato_malo(client, db_session, salida):
    await _sembrar(db_session, salida)
    assert _zip(await client.get("/api/admin/casos/export?desde=2026-12-05&hasta=2026-12-05")).read("casos.jsonl")
    assert not _zip(await client.get("/api/admin/casos/export?hasta=2026-12-04")).read("casos.jsonl")
    assert (await client.get("/api/admin/casos/export?desde=ayer")).status_code == 422


@pytest.mark.asyncio
async def test_imagen_sale_sin_exif(client, db_session, salida):
    from PIL import Image
    buf = io.BytesIO()
    ex = Image.Exif(); ex[0x010F] = "CamaraSecreta"
    Image.new("RGB", (4, 4), "red").save(buf, format="JPEG", exif=ex)
    await _sembrar(db_session, salida)
    (salida / f"_casos/{QID}/ab12cd.pdf").write_bytes(buf.getvalue())
    caso = await db_session.get(CasoIA, QID)
    caso.datos = {**caso.datos, "archivos": [{**caso.datos["archivos"][0], "nombre": "foto.jpg"}]}
    await db_session.commit()
    z = _zip(await client.get("/api/admin/casos/export?planos=si"))
    jpg = [n for n in z.namelist() if n.endswith(".jpg")]
    assert jpg and b"CamaraSecreta" not in z.read(jpg[0]) and not Image.open(io.BytesIO(z.read(jpg[0]))).getexif()


@pytest.mark.asyncio
async def test_sin_sesion_401(client_no_auth):
    assert (await client_no_auth.get("/api/admin/casos/export")).status_code == 401
