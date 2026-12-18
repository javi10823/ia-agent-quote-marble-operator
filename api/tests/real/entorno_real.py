"""Entorno del runner con el modelo real: base SQLite en memoria, Google falso, catálogo congelado y la red cerrada
salvo UNA cosa: HTTPS a api.anthropic.com:443, solo para /v1/messages.

Nada de esto vive en `app/`. Reutiliza los helpers de tests/golden (servidor_e2e._entorno_de_test, entorno.congelar_mundo,
entorno.bloquear_red) sin tocarlos. La clave llega por `os.environ` y NUNCA se lee de api/.env."""
from __future__ import annotations

import contextlib
import os
import socket
import tempfile

import httpx

HOST = "api.anthropic.com"
RUTA_PERMITIDA = "/v1/messages"
PROXIES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


class RedBloqueada(Exception):
    pass


def entorno_de_test(clave: str) -> str:
    """Pisa (no setdefault) todo lo que la app lee del entorno, ANTES de importarla. Devuelve el directorio temporal."""
    tmp = tempfile.mkdtemp(prefix="real-marble-")
    os.environ.update({
        "DATABASE_URL": "sqlite+aiosqlite://", "ANTHROPIC_API_KEY": clave, "APP_ENV": "test",
        "SECRET_KEY": "real-secret-key-solo-para-test-0123456789", "GOOGLE_DRIVE_FOLDER_ID": "real-falso",
        "GOOGLE_SERVICE_ACCOUNT_FILE": "no-existe.json", "SERVICE_ACCOUNT_BASE64": "", "QUOTE_API_KEY": "",
        "OUTPUT_DIR": os.path.join(tmp, "output"), "CATALOG_VOLUME_DIR": "", "CORS_ORIGINS": '["http://127.0.0.1:3000"]',
        "GOOGLE_OAUTH_CLIENT_ID": "", "GOOGLE_OAUTH_CLIENT_SECRET": "", "GOOGLE_OAUTH_REDIRECT_URI": "",
    })
    os.environ.pop("ANTHROPIC_BASE_URL", None)     # el SDK usa api.anthropic.com
    return tmp


def importar_config_sin_env() -> None:
    """Settings lee además un `.env` del directorio actual: se importa la config desde un directorio vacío."""
    aqui = os.getcwd()
    os.chdir(tempfile.mkdtemp(prefix="real-vacio-"))
    try:
        import app.core.config  # noqa: F401
    finally:
        os.chdir(aqui)


def cerrar_red_salvo_anthropic(monkeypatch, anotar, *, getaddrinfo=None, conectar=None, transporte=None) -> set:
    """Parte de bloquear_red (todo cerrado) y deja pasar una sola cosa. Devuelve el conjunto de IPs resueltas.

    `getaddrinfo`, `conectar` y `transporte` son los originales (inyectables para probar sin red)."""
    if any(os.environ.get(v) for v in PROXIES):
        raise RedBloqueada("hay un proxy en el entorno (HTTPS_PROXY/...): falla cerrado, el tráfico no sería a api.anthropic.com")
    getaddrinfo = getaddrinfo or socket.getaddrinfo
    conectar = conectar or socket.socket.connect
    transporte = transporte or httpx.AsyncHTTPTransport.handle_async_request
    ips: set[str] = set()

    def no(donde):
        msg = f"ACCESO A LA RED bloqueado: {donde}"
        anotar(msg)
        raise RedBloqueada(msg)

    def _sync(donde):
        def _f(*a, **k):
            no(donde)
        return _f

    from anthropic._base_client import SyncAPIClient

    monkeypatch.setattr(SyncAPIClient, "request", _sync("SyncAPIClient.request"))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _sync("httpx.HTTPTransport"))

    async def _transporte(self, request):
        u = request.url
        if not (u.scheme == "https" and u.host == HOST and (u.port in (None, 443)) and u.path.startswith(RUTA_PERMITIDA)
                and "/batches" not in u.path):
            no(f"httpx {u.scheme}://{u.host}:{u.port}{u.path}")
        return await transporte(self, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _transporte)

    def _resolver(host, *a, **k):
        if host != HOST:
            no(f"getaddrinfo {host}")
        res = getaddrinfo(host, *a, **k)
        ips.update(r[4][0] for r in res)
        return res

    monkeypatch.setattr(socket, "getaddrinfo", _resolver)

    def _connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            if not (isinstance(address, tuple) and address and address[0] in ips):
                no(f"socket.connect {address}")
        return conectar(self, address)

    monkeypatch.setattr(socket.socket, "connect", _connect)

    def _connect_ex(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            no(f"socket.connect_ex {address}")
        return 0

    monkeypatch.setattr(socket.socket, "connect_ex", _connect_ex)
    return ips


def sin_reintentos_del_sdk(monkeypatch) -> None:
    """max_retries=0 en todos los clientes: los reintentos los maneja la guardia (cuentan para el tope)."""
    import anthropic

    for clase in (anthropic.AsyncAnthropic, anthropic.Anthropic):
        original = clase.__init__

        def _init(self, *a, __o=original, **k):
            k["max_retries"] = 0
            __o(self, *a, **k)

        monkeypatch.setattr(clase, "__init__", _init)


@contextlib.asynccontextmanager
async def base_y_cliente():
    """Base SQLite en memoria + cliente HTTP con cookie para UN caso (como tests/conftest.py: db_engine + client).
    Devuelve (client, engine). Importa `app` recién acá (el entorno ya está pisado)."""
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    import app.core.database as db_mod
    import app.models.usage  # noqa: F401  (registra token_usage antes de create_all)
    from app.core import auth
    from app.core.database import Base, get_db
    from app.main import app

    auth._chat_limiter._hits.clear()    # el límite de chats por minuto es por proceso: cada caso arranca de cero
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalogs (name VARCHAR(100) PRIMARY KEY, content JSON NOT NULL, "
                                "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalog_backups (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                                "catalog_name VARCHAR(100) NOT NULL, content JSON NOT NULL, source_file VARCHAR(500), "
                                "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, stats JSON)"))
    fabrica = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _get_db():
        async with fabrica() as sesion:
            yield sesion

    app.dependency_overrides[get_db] = _get_db
    original = db_mod.AsyncSessionLocal
    db_mod.AsyncSessionLocal = fabrica
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                               cookies={auth.COOKIE_NAME: auth.create_token("real@test.com")}) as cliente:
            yield cliente, engine
    finally:
        app.dependency_overrides.clear()
        db_mod.AsyncSessionLocal = original
        await engine.dispose()


async def gasto_registrado(engine) -> dict:
    """Cruce con la tabla token_usage del caso (filas que escribe la propia app): {filas, usd}."""
    from sqlalchemy import text

    async with engine.connect() as conn:
        fila = (await conn.execute(text("SELECT COUNT(*), COALESCE(SUM(cost_usd), 0) FROM token_usage"))).one()
    return {"filas": int(fila[0]), "usd": round(float(fila[1]), 6)}
