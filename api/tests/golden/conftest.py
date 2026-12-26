"""Runner mínimo de los flujos completos: el modelo habla por un cassette escrito a mano y la red está CERRADA.

Los bloqueos de red viven SOLO acá (no afectan al resto de la suite). Cualquier falta/sobra/acceso a la red se anota
en el `Registro` y el finalizer de abajo hace fallar el test aunque la app haya tragado la excepción.
"""
from __future__ import annotations

import json

import pytest
import pytest_asyncio

import app.models.usage  # noqa: F401  (registra token_usage en el metadata antes de create_all)

from tests.golden import cassette as C
from tests.golden.entorno import bloquear_red, congelar_mundo


@pytest.fixture(autouse=True)
def registro(monkeypatch):
    r = C.Registro()
    from app.core import auth

    auth._chat_limiter._hits.clear()   # el límite de 20 chats/min es por proceso: cada test arranca de cero (solo estado)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")

    bloquear_red(monkeypatch, r.anotar)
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


@pytest.fixture
def mundo(monkeypatch):
    """Catálogo, config y arquitectos fijos (ver entorno.congelar_mundo). Devuelve (pedidos, desconocidos)."""
    pedidos, desconocidos = congelar_mundo(monkeypatch)
    yield pedidos, desconocidos
    assert desconocidos == [], f"catálogos sin congelar pedidos por la app: {desconocidos}"


def leer_sse(texto: str) -> list[dict]:
    out = []
    for linea in texto.splitlines():
        if linea.startswith("data: "):
            out.append(json.loads(linea[6:]))
    return out


@pytest.fixture
def documentos(monkeypatch, tmp_path):
    """Los archivos se escriben en una carpeta temporal y Drive queda cerrado (devuelve ok falso). Devuelve la carpeta."""
    from app.modules.agent.tools import document_tool, drive_tool

    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(document_tool, "OUTPUT_DIR", tmp_path)

    async def _sin_drive(*a, **k):
        return {"ok": False, "error": "Drive cerrado en los tests"}

    for nombre in ("upload_single_file_to_drive", "upload_to_drive", "delete_drive_file"):
        monkeypatch.setattr(drive_tool, nombre, _sin_drive)
    return tmp_path
