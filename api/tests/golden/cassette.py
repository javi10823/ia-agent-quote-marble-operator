"""Cassette de respuestas del modelo: reemplaza al SDK de Anthropic con respuestas escritas A MANO.

Idea: la app y los tests son los de siempre (HTTP real contra la app, base SQLite); lo ÚNICO que cambia es lo que
contesta el modelo. Cada respuesta vive en un .jsonl (una línea por respuesta) y se busca por una clave que sale de
TODO lo que se le mandó al modelo (operación, modelo, system, tools, mensajes, temperature, max_tokens y adjuntos).

Reglas que se hacen cumplir acá:
- Una clave no cargada (falta), una llamada de más (sobra), una llamada al SDK que no pasó por el doble o cualquier
  acceso a la red se REGISTRAN y además lanzan una excepción. La app traga muchas excepciones, así que el registro es
  lo que hace fallar al test (ver `Registro` y el `finalizer` de conftest.py).
- Emparejamos por clave, no por orden: las llamadas en paralelo (asyncio.gather) no dependen del orden.
- Misma clave con distinta respuesta: falla al cargar.
- Al final cada clave se consumió exactamente `veces`.
- Nunca se escribe ningún archivo desde acá: si falta una clave el error imprime la clave y el pedido normalizado
  (así se escribe la respuesta a mano).

Los precios no se tocan acá: el mundo congelado (catálogo/config/arquitectos) lo arma conftest.py.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
from types import SimpleNamespace

CASOS_DIR = os.path.join(os.path.dirname(__file__), "casos")

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_FECHA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?")
_FECHA_AR = re.compile(r"(?<![\d.,])\d{1,2}[./-]\d{1,2}[./-]\d{4}(?![\d.,])")


class CassetteError(Exception):
    """Falta, sobra o acceso a red. Es una excepción A PROPÓSITO: la app suele tragarla, por eso también se registra."""


class Registro:
    """Todo lo que el doble vio de MALO en un test. El finalizer de conftest.py falla si quedó algo."""

    def __init__(self) -> None:
        self.incidentes: list[str] = []
        self.cassettes: list["Cassette"] = []

    def anotar(self, texto: str) -> None:
        self.incidentes.append(texto)

    def tomar(self) -> list[str]:
        """Los incidentes que un test de la propia infraestructura DECLARA esperados (y los limpia)."""
        out, self.incidentes = self.incidentes, []
        return out

    def pendientes(self) -> list[str]:
        out = list(self.incidentes)
        for c in self.cassettes:
            out.extend(c.sin_consumir())
        return out


# ── normalización ────────────────────────────────────────────────────────────────────────────────────────────

def _texto(s: str) -> str:
    s = _UUID.sub("<UUID>", s)
    s = _FECHA_ISO.sub("<FECHA>", s)
    return _FECHA_AR.sub("<FECHA>", s)


def _plano(obj):
    """Lo que se le manda al SDK, como JSON puro (los bloques pueden ser objetos pydantic)."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json", exclude_none=True)
    if isinstance(obj, (bytes, bytearray)):
        return {"bytes_sha256": hashlib.sha256(bytes(obj)).hexdigest()}
    return str(obj)


def normalizar(x):
    """UUID -> <UUID>, fechas -> <FECHA>, se saca cache_control y los adjuntos quedan como su huella.
    NO se tocan saltos de línea, cantidades ni unidades."""
    if isinstance(x, str):
        return _texto(x)
    if isinstance(x, dict):
        d = {k: normalizar(v) for k, v in x.items() if k != "cache_control"}
        src = d.get("source")
        if d.get("type") in ("image", "document") and isinstance(src, dict) and "data" in src:
            d["source"] = {"adjunto_sha256": hashlib.sha256(str(src["data"]).encode()).hexdigest(),
                           "media_type": src.get("media_type")}
        return d
    if isinstance(x, (list, tuple)):
        return [normalizar(v) for v in x]
    if x is None or isinstance(x, (int, float, bool)):
        return x
    return normalizar(json.loads(json.dumps(x, default=_plano)))


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def operacion_actual() -> str:
    """Primer frame bajo app/ (p. ej. text_parser._parse_measurements_una_vez). Se calcula AL LLAMAR: algunas
    llamadas se envuelven en una tarea (asyncio.wait_for) y desde ahí la pila ya no trae a la app."""
    f = sys._getframe(1)
    while f is not None:
        nombre = f.f_globals.get("__name__", "")
        if nombre.startswith("app."):
            return f'{nombre.rsplit(".", 1)[-1]}.{f.f_code.co_name}'
        f = f.f_back
    return "desconocida"


def pedido_normalizado(operacion: str, kw: dict) -> dict:
    n = lambda k: normalizar(kw.get(k))  # noqa: E731
    return {"operacion": operacion, "model": kw.get("model"), "system": n("system"), "tools": n("tools") or [],
            "messages": n("messages"), "temperature": kw.get("temperature"), "max_tokens": kw.get("max_tokens")}


def clave_de(pedido: dict) -> str:
    return _sha(pedido)


def resumen(pedido: dict) -> dict:
    """Lo que se guarda en la línea del cassette. system y tools (gigantes y compartidos con rules/) quedan como
    huella + largo + inicio; los mensajes van COMPLETOS: es lo que hay que leer para escribir la respuesta."""
    sistema = json.dumps(pedido["system"], ensure_ascii=False)
    return {**{k: v for k, v in pedido.items() if k not in ("system", "tools")},
            "system": {"sha256": _sha(pedido["system"]), "chars": len(sistema), "inicio": sistema[:160]},
            "tools": {"sha256": _sha(pedido["tools"]), "nombres": [t.get("name") for t in pedido["tools"]]}}


# ── cassette ─────────────────────────────────────────────────────────────────────────────────────────────────

def _cargar_lineas(ruta: str) -> list[dict]:
    with open(ruta, encoding="utf-8") as f:
        return [json.loads(x) for x in f.read().splitlines() if x.strip() and not x.lstrip().startswith("#")]


class Cassette:
    def __init__(self, registro: Registro, nombres: list[str]) -> None:
        self.registro = registro
        self.entradas: dict[str, dict] = {}
        self.consumidas: dict[str, int] = {}
        for nombre in nombres:
            for linea in _cargar_lineas(os.path.join(CASOS_DIR, f"{nombre}.jsonl")):
                self._agregar(linea, nombre)
        registro.cassettes.append(self)

    def _agregar(self, linea: dict, origen: str) -> None:
        clave = linea["clave"]
        if not linea.get("anonimizado"):
            raise CassetteError(f"{origen}: la línea {clave[:12]} no está marcada anonimizado:true")
        previa = self.entradas.get(clave)
        if previa is not None:
            if previa["respuesta"] != linea["respuesta"]:
                raise CassetteError(f"{origen}: la clave {clave[:12]} aparece con DOS respuestas distintas")
            return  # mismo contenido en otro archivo (casos que reutilizan lecturas): una sola entrada
        if linea["veces"] < 1:
            raise CassetteError(f"{origen}: la clave {clave[:12]} tiene veces < 1")
        self.entradas[clave] = linea
        self.consumidas[clave] = 0

    def sin_consumir(self) -> list[str]:
        return [f"cassette: la clave {k[:12]} ({e['operacion']}) se consumió {self.consumidas[k]} de {e['veces']} veces"
                for k, e in self.entradas.items() if self.consumidas[k] != e["veces"]]

    def buscar(self, operacion: str, kw: dict) -> str:
        """Devuelve la clave encontrada o anota + lanza. No escribe nada."""
        pedido = pedido_normalizado(operacion, kw)
        clave = clave_de(pedido)
        if clave not in self.entradas:
            linea = {"clave": clave, "operacion": operacion, "veces": 1, "anonimizado": True,
                     "respuesta": {"content": ["<A MANO>"], "stop_reason": "end_turn"},
                     "request_normalizado": resumen(pedido)}
            pedido_txt = json.dumps(resumen(pedido), ensure_ascii=False, indent=1)
            msg = (f"FALTA en el cassette: {operacion} clave={clave}\n"
                   f"Pedido normalizado (system y tools como huella):\n{pedido_txt}\n"
                   f"LINEA_JSON: {json.dumps(linea, ensure_ascii=False)}")
            self.registro.anotar(msg)
            raise CassetteError(msg)
        return clave

    def consumir(self, clave: str) -> dict:
        e = self.entradas[clave]
        self.consumidas[clave] += 1
        if self.consumidas[clave] > e["veces"]:
            self.consumidas[clave] = e["veces"]  # la sobra queda en el registro (no se cuenta dos veces)
            msg = f"SOBRA una llamada: {e['operacion']} clave={clave[:12]} ya se consumió {e['veces']} veces"
            self.registro.anotar(msg)
            raise CassetteError(msg)
        return copy.deepcopy(e["respuesta"])


# ── doble del SDK ────────────────────────────────────────────────────────────────────────────────────────────

def _mensaje(respuesta: dict, model: str):
    import anthropic

    return anthropic.types.Message.model_validate({
        "id": "msg_golden", "type": "message", "role": "assistant", "model": model or "golden",
        "content": respuesta["content"], "stop_reason": respuesta.get("stop_reason", "end_turn"),
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})


class _Flujo:
    """Doble de `client.messages.stream(...)`: `async with` + `async for` de eventos + `get_final_message()`."""

    def __init__(self, cassette: Cassette, clave: str, model: str, kw_error: CassetteError | None = None) -> None:
        self._c, self._clave, self._model, self._error = cassette, clave, model, kw_error
        self._final = None

    async def __aenter__(self):
        if self._error:
            raise self._error
        self._final = _mensaje(self._c.consumir(self._clave), self._model)
        return self

    async def __aexit__(self, *a):
        return False

    def __aiter__(self):
        async def _eventos():
            for i, b in enumerate(self._final.content):
                if b.type == "text":
                    yield SimpleNamespace(type="content_block_start", index=i, content_block=SimpleNamespace(type="text", text=""))
                    yield SimpleNamespace(type="content_block_delta", index=i, delta=SimpleNamespace(type="text_delta", text=b.text))
                elif b.type == "tool_use":
                    yield SimpleNamespace(type="content_block_start", index=i,
                                          content_block=SimpleNamespace(type="tool_use", id=b.id, name=b.name, input={}))
        return _eventos()

    async def get_final_message(self):
        return self._final


def instalar(monkeypatch, cassette: Cassette | None, registro: Registro) -> None:
    """Reemplaza A NIVEL DE CLASE (cubre todas las instancias de AsyncAnthropic/Anthropic, también `self.client`)."""
    from anthropic.resources.messages import AsyncMessages, Messages

    def _create(self, **kw):
        operacion = operacion_actual()
        try:
            clave = _buscar(operacion, kw)
            error = None
        except CassetteError as e:
            clave, error = None, e

        async def _correr():
            if error:
                raise error
            return _mensaje(cassette.consumir(clave), kw.get("model"))
        return _correr()

    def _stream(self, **kw):
        operacion = operacion_actual()
        try:
            clave, error = _buscar(operacion, kw), None
        except CassetteError as e:
            clave, error = None, e
        return _Flujo(cassette, clave, kw.get("model"), error)

    def _buscar(operacion, kw):
        if cassette is None:
            msg = f"llamada al modelo SIN cassette: {operacion} model={kw.get('model')}"
            registro.anotar(msg)
            raise CassetteError(msg)
        return cassette.buscar(operacion, kw)

    def _sync(self, **kw):
        msg = f"llamada SÍNCRONA al modelo (no soportada por el doble): {operacion_actual()}"
        registro.anotar(msg)
        raise CassetteError(msg)

    monkeypatch.setattr(AsyncMessages, "create", _create)
    monkeypatch.setattr(AsyncMessages, "stream", _stream)
    monkeypatch.setattr(Messages, "create", _sync)
    monkeypatch.setattr(Messages, "stream", _sync)
