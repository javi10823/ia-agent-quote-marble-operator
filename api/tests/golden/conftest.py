"""Runner mínimo de los flujos completos: el modelo habla por un cassette escrito a mano y la red está CERRADA.

Los bloqueos de red viven SOLO acá (no afectan al resto de la suite). Cualquier falta/sobra/acceso a la red se anota
en el `Registro` y el finalizer de abajo hace fallar el test aunque la app haya tragado la excepción.
"""
from __future__ import annotations

import copy
import json
import socket

import httpx
import pytest
import pytest_asyncio

import app.models.usage  # noqa: F401  (registra token_usage en el metadata antes de create_all)

from tests.evaluation import aprobados_motor as M
from tests.golden import cassette as C


@pytest.fixture(autouse=True)
def registro(monkeypatch):
    r = C.Registro()
    from app.core import auth

    auth._chat_limiter._hits.clear()   # el límite de 20 chats/min es por proceso: cada test arranca de cero (solo estado)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")

    def _bloqueo(donde):
        def _f(*a, **k):
            msg = f"ACCESO A LA RED bloqueado: {donde}"
            r.anotar(msg)
            raise C.CassetteError(msg)
        return _f

    def _bloqueo_async(donde):
        async def _f(*a, **k):
            msg = f"ACCESO A LA RED bloqueado: {donde}"
            r.anotar(msg)
            raise C.CassetteError(msg)
        return _f

    from anthropic._base_client import AsyncAPIClient, SyncAPIClient

    monkeypatch.setattr(AsyncAPIClient, "request", _bloqueo_async("AsyncAPIClient.request"))
    monkeypatch.setattr(SyncAPIClient, "request", _bloqueo("SyncAPIClient.request"))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _bloqueo_async("httpx.AsyncHTTPTransport"))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _bloqueo("httpx.HTTPTransport"))
    _connect = socket.socket.connect

    def _connect_bloqueado(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            msg = f"ACCESO A LA RED bloqueado: socket.connect {address}"
            r.anotar(msg)
            raise C.CassetteError(msg)
        return _connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", _connect_bloqueado)
    C.instalar(monkeypatch, None, r)  # sin cassette: cualquier llamada al modelo queda registrada
    yield r
    comprobar(r)  # finalizer: nada registrado, todas las claves consumidas `veces`


def comprobar(r: "C.Registro") -> None:
    pendientes = r.pendientes()
    if pendientes:
        pytest.fail("El doble del modelo/red vio problemas:\n- " + "\n- ".join(pendientes), pytrace=False)


@pytest.fixture
def golden(registro, monkeypatch):
    """usar("caso", ...) carga esos .jsonl y reemplaza al SDK por ellos."""
    def usar(*nombres: str) -> C.Cassette:
        c = C.Cassette(registro, list(nombres))
        C.instalar(monkeypatch, c, registro)
        return c
    return usar


# ── mundo congelado: varios materiales a la vez (mundo_congelado de aprobados_motor admite uno) ──────────────

def _imp(item: dict) -> dict:
    return M._item_precio(item)


MATERIALES = {
    "materials-silestone": [{"sku": "SILESTONENORTE", "name": "SILESTONE BLANCO NORTE", "material_type": "silestone",
                             "category": "cuarzo", "thickness_mm": 20, "unit": "m2", "price_includes_vat": False,
                             "price_usd": 429.0, "currency": "USD", "plate_size": "estandar", "plate_m2": 4.2}],
    "materials-granito-importado": [{"sku": "GRANITONEGROBRASIL", "name": "GRANITO NEGRO BRASIL EXTRA",
                                     "material_type": "granito", "category": "piedra_natural", "thickness_mm": 20,
                                     "unit": "m2", "price_includes_vat": False, "price_usd": 228.0, "currency": "USD",
                                     "origin": "importado"}],
    "materials-granito-nacional": [{"sku": "GRISMARA", "name": "GRANITO GRIS MARA EXTRA 2 ESP", "material_type": "granito",
                                    "category": "piedra_natural", "thickness_mm": 20, "unit": "m2",
                                    "price_includes_vat": False, "price_ars": 185806.03, "currency": "ARS", "origin": "nacional"}],
}
MANO_DE_OBRA = [{"sku": s, "name": s, "task": s, "price_ars": p, "price_includes_vat": False} for s, p in [
    ("PEGADOPILETA", 53840.17), ("ANAFE", 35617.36), ("AGUJEROAPOYO", 35617.36), ("COLOCACION", 49698.65),
    ("REGRUESO", 13810.06), ("TOMAS", 6460.84)]]
FLETES = [{"sku": "ENVIOROS", "location": "FLETE ROSARIO + TOMA DE MEDIDAS", "price_ars": 42975.21, "currency": "ARS",
           "price_includes_vat": False},
          {"sku": "ENVFUNES", "location": "FUNES", "price_ars": 61983.47, "currency": "ARS", "price_includes_vat": False}]


@pytest.fixture
def mundo(monkeypatch):
    """Catálogo, config y arquitectos fijos. Devuelve (pedidos, desconocidos): los catálogos que se pidieron y los
    que no estaban congelados (un precio sin congelar NO pasa: el test lo verifica)."""
    from app.core import company_config
    from app.modules.agent.tools import catalog_tool

    cats = {"labor": [_imp(i) for i in MANO_DE_OBRA], "delivery-zones": [_imp(i) for i in FLETES], "sinks": [],
            "architects": [], "stock": [], "material-atributos": []}
    cats.update({k: [_imp(i) for i in v] for k, v in MATERIALES.items()})
    pedidos, desconocidos = [], []

    def _fake(name: str):
        pedidos.append(name)
        if name in cats:
            return copy.deepcopy(cats[name])
        if name.startswith("materials-") or name in M.CATALOGOS_VACIOS_PERMITIDOS:
            return []
        desconocidos.append(name)
        return []

    monkeypatch.setattr(catalog_tool, "_load_catalog", _fake)
    catalog_tool._catalog_cache.clear()
    monkeypatch.setattr(company_config, "_cache", copy.deepcopy(M.cargar_config_congelada()))
    monkeypatch.setattr(company_config, "_cache_ts", None)
    yield pedidos, desconocidos
    assert desconocidos == [], f"catálogos sin congelar pedidos por la app: {desconocidos}"


def leer_sse(texto: str) -> list[dict]:
    out = []
    for linea in texto.splitlines():
        if linea.startswith("data: "):
            out.append(json.loads(linea[6:]))
    return out
