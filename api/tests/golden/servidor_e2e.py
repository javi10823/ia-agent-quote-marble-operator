"""Servidor de la API para los tests de Playwright con backend real (SOLO local y CI; nunca producción).

Uso, desde api/:   E2E_USER=... E2E_PASS=... python -m tests.golden.servidor_e2e

Qué es real: la app FastAPI completa (rutas, middleware, cookie, base SQLite, motor de cálculo). Qué es falso:
- el modelo: lo contesta un cassette escrito a mano (tests/golden/casos/*.jsonl), elegido por test con
  POST /__e2e/inicio {"cassettes": [...]}; la red está cerrada igual que en tests/golden;
- el catálogo y la config de precios: los mismos congelados de tests/golden (entorno.congelar_mundo);
- la base: un SQLite en memoria que se descarta al cerrar.

Nada de esto vive en app/: los parches son de proceso (pytest.MonkeyPatch) y el router de control /__e2e se monta
acá, solo en este proceso. Escucha SOLO en 127.0.0.1 y rechaza a cualquier cliente que no sea loopback.
Sin E2E_USER / E2E_PASS no arranca (las credenciales de test son constantes inventadas del repo, no reales).
"""
from __future__ import annotations

import os
import sys
import tempfile

PUERTO = int(os.environ.get("E2E_API_PORT", "8765"))
ORIGENES_WEB = os.environ.get("E2E_WEB_ORIGIN", "http://127.0.0.1:3187")


def _entorno_de_test() -> str:
    """Pisa (no setdefault) todo lo que la app lee del entorno, ANTES de importarla. Devuelve el directorio temporal."""
    if not os.environ.get("E2E_USER") or not os.environ.get("E2E_PASS"):
        sys.exit("servidor_e2e: faltan E2E_USER / E2E_PASS (constantes de test, ver web/tests/e2e-real/comun.ts)")
    tmp = tempfile.mkdtemp(prefix="e2e-marble-")
    os.environ.update({
        # SQLite EN MEMORIA (una sola conexión compartida, como en tests/): con un archivo, el motor abre una conexión
        # nueva por sesión y una escritura que espera a otra sesión abierta del mismo pedido se bloquea ("database is
        # locked") hasta el timeout; en Postgres, que es la base real, eso no pasa.
        "DATABASE_URL": "sqlite+aiosqlite://",
        "ANTHROPIC_API_KEY": "sk-test-fake-key",
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",     # puerto cerrado: aunque el doble fallara, no sale a internet
        "APP_ENV": "test",
        "SECRET_KEY": "e2e-secret-key-solo-para-test-0123456789",
        "GOOGLE_DRIVE_FOLDER_ID": "e2e-falso",
        "GOOGLE_SERVICE_ACCOUNT_FILE": "no-existe.json",
        "SERVICE_ACCOUNT_BASE64": "",
        "QUOTE_API_KEY": "",
        "OUTPUT_DIR": os.path.join(tmp, "output"),
        "CATALOG_VOLUME_DIR": "",
        "CORS_ORIGINS": f'["{ORIGENES_WEB}"]',
        "GOOGLE_OAUTH_CLIENT_ID": "", "GOOGLE_OAUTH_CLIENT_SECRET": "", "GOOGLE_OAUTH_REDIRECT_URI": "",
    })
    return tmp


TMP = _entorno_de_test()

# Settings lee además un `.env` del directorio actual: se importa la config desde un directorio vacío para que un
# api/.env real (claves de verdad) NO se cargue nunca en este proceso. Todo lo que importa ya está pisado arriba.
_aqui = os.getcwd()
os.chdir(tempfile.mkdtemp(prefix="e2e-vacio-"))
try:
    import app.core.config  # noqa: E402,F401
finally:
    os.chdir(_aqui)

import pytest  # noqa: E402
from fastapi import APIRouter, HTTPException, Request  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from sqlalchemy import text  # noqa: E402

import app.main as main  # noqa: E402
import app.models.usage  # noqa: E402,F401  (registra token_usage antes de create_all)
from app.core import auth, catalog_dir  # noqa: E402

from tests.golden import cassette as C  # noqa: E402
from tests.golden.entorno import bloquear_red, congelar_mundo  # noqa: E402

# ── parches de PROCESO (valen toda la vida del servidor) ─────────────────────────────────────────────────────

_proceso = pytest.MonkeyPatch()


async def _sin_hacer(*a, **k):
    return None


# el ping de caché (llama al modelo) y el barrido de casos no corren: solo agregarían «faltas» de cassette
_proceso.setattr(main, "_cache_keepalive_loop", _sin_hacer)
_proceso.setattr(main, "_barrido_casos_inicial", _sin_hacer)
# el catálogo sale del mundo congelado, no de los JSON de api/catalog
_proceso.setattr(catalog_dir, "seed_catalogs_to_db", _sin_hacer)

_init_db_original = main.init_db


async def _init_db_e2e():
    from app.core.auth import create_user
    from app.core.database import AsyncSessionLocal, engine

    await _init_db_original()
    async with engine.begin() as conn:      # mismas tablas no-ORM que crea tests/conftest.py
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalogs (name VARCHAR(100) PRIMARY KEY, "
                                "content JSON NOT NULL, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalog_backups (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                                "catalog_name VARCHAR(100) NOT NULL, content JSON NOT NULL, source_file VARCHAR(500), "
                                "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, stats JSON)"))
    async with AsyncSessionLocal() as db:
        await create_user(os.environ["E2E_USER"], os.environ["E2E_PASS"], db)


_proceso.setattr(main, "init_db", _init_db_e2e)

# ── mundo por test: cassette + red cerrada + catálogo congelado ──────────────────────────────────────────────

_estado: dict = {"mp": None, "registro": None, "desconocidos": []}


def _armar(cassettes: list[str]) -> None:
    if _estado["mp"] is not None:
        _estado["mp"].undo()
    mp = pytest.MonkeyPatch()
    registro = C.Registro()
    bloquear_red(mp, registro.anotar)
    _pedidos, desconocidos = congelar_mundo(mp)
    cassette = C.Cassette(registro, cassettes) if cassettes else None
    C.instalar(mp, cassette, registro)
    auth._chat_limiter._hits.clear()     # 20 chats/min y 10 logins/min por IP: cada test arranca de cero
    auth._login_limiter._hits.clear()
    _estado.update(mp=mp, registro=registro, desconocidos=desconocidos)


class _Inicio(BaseModel):
    cassettes: list[str] = []


control = APIRouter(prefix="/__e2e")


def _solo_loopback(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1"):
        raise HTTPException(status_code=403, detail="solo loopback")


@control.post("/inicio")
async def inicio(body: _Inicio, request: Request):
    _solo_loopback(request)
    _armar(body.cassettes)
    return {"ok": True, "cassettes": body.cassettes}


@control.get("/reporte")
async def reporte(request: Request):
    """Equivale al finalizador de tests/golden/conftest.py: faltas, sobras, red y claves sin consumir."""
    _solo_loopback(request)
    r = _estado["registro"]
    return {"incidentes": r.pendientes() if r else [], "catalogos_sin_congelar": list(_estado["desconocidos"])}


main.app.include_router(control)
auth.PUBLIC_ROUTES.update({"/__e2e/inicio", "/__e2e/reporte"})   # el middleware consulta el set en cada request
_armar([])                                                       # antes del primer /inicio: red cerrada y sin cassette


if __name__ == "__main__":
    import uvicorn

    # UN solo proceso: el cassette y los parches viven en memoria
    uvicorn.run(main.app, host="127.0.0.1", port=PUERTO, workers=1, log_level="warning")
