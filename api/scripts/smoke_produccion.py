"""Smoke de producción de SOLO LECTURA (capa D del plan de evaluación). Se lanza a mano; NUNCA desde pytest ni desde la CI.

    python scripts/smoke_produccion.py --seco                        # muestra el plan. Sin token, sin red, no abre sockets
    MARBLE_SMOKE_TOKEN=<jwt> python scripts/smoke_produccion.py      # corre contra producción (lo decide Javi)
    MARBLE_SMOKE_TOKEN=<jwt> python scripts/smoke_produccion.py --incluir-calculo   # ver «Qué escribe» abajo

Qué hace: pide la lista de presupuestos y, de los primeros, el pedido (y, si se pide, el cálculo), y chequea invariantes
ESTRUCTURALES (totales finitos y ≥ 0, estado válido, plazo y localidad en lo enviado). No compara precios contra nada.

Por qué es de solo lectura (por construcción, no por buena conducta):
  - `ClienteSoloLectura.send` (por donde pasa TODO método de httpx) lanza antes de enviar si el método no es GET.
  - Lista blanca de rutas fijas, un host (`HOST_PERMITIDO`), https, puerto 443, sin redirecciones, sin proxy del entorno.
  - Tope duro de `MAX_REQUESTS` pedidos y `TIMEOUT` segundos.
  - El token sale SOLO de la variable `MARBLE_SMOKE_TOKEN`; no se aceptan usuario ni contraseña; ni el token ni los
    headers (tampoco `X-Refreshed-Token`) ni los cuerpos de las respuestas se imprimen.

Qué escribe (y por eso NO está en la lista por defecto): `GET /api/quotes/{id}` hace commit (completa cliente/teléfono/mail
de forma diferida) y NUNCA se pide. `GET /api/quotes/{id}/calculation` guarda la marca «Revisar» del vigía (UPDATE de
`quotes.vigia` + commit en `refrescar_marca`): solo se pide con `--incluir-calculo`, a conciencia. `/health` y `/pedido` solo leen.

Códigos de salida: 0 bien · 1 invariante roto · 2 infraestructura (red, 5xx, token vencido, tope) · 3 se negó a correr.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

# Producción actual según web/.env.example y web/README.md. [Hipótesis: el dueño lo confirma.] Cambiarlo acá, y solo acá.
HOST_PERMITIDO = "ia-agent-quote-marble-operator-production.up.railway.app"
PUERTO_PERMITIDO = 443
MAX_REQUESTS = 25
TIMEOUT = 10.0
LIMITE_LISTA = 20
ESTADOS = {"draft", "pending", "validated", "sent"}
_ORDEN_ESTADO = {"sent": 0, "validated": 1, "pending": 2, "draft": 3}

_ID = r"[A-Za-z0-9_-]{1,80}"
# (regex del path, query exacta permitida). `/api/quotes/{id}` a secas NO está: escribe.
RUTAS_PERMITIDAS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"/health"), ""),
    (re.compile(r"/api/quotes"), f"limit={LIMITE_LISTA}&offset=0"),
    (re.compile(rf"/api/quotes/{_ID}/pedido"), ""),
    (re.compile(rf"/api/quotes/{_ID}/calculation"), ""),
]
_RUTAS_QUE_ESCRIBEN = (re.compile(rf"/api/quotes/{_ID}/calculation"),)


class Negado(Exception):
    """El script se niega a enviar o a correr (código 3)."""


class Infra(Exception):
    """Problema de infraestructura, no del dato (código 2)."""


class ClienteSoloLectura(httpx.Client):
    """httpx.Client que solo puede hacer GET a la lista blanca. Todo pasa por `send`: no hay otro camino al socket."""

    def __init__(self, base_url: str, token: str, *, incluir_calculo: bool = False, transport=None):
        self.pedidos = 0
        self._incluir_calculo = incluir_calculo
        super().__init__(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=TIMEOUT,
            follow_redirects=False,
            trust_env=False,  # sin HTTP(S)_PROXY del entorno: el token no pasa por un intermediario
            transport=transport,
        )

    def send(self, request: httpx.Request, **kwargs):  # type: ignore[override]
        if request.method != "GET":
            raise Negado(f"método {request.method} no permitido: este cliente solo hace GET")
        url = request.url
        if url.scheme != "https" or url.host != HOST_PERMITIDO or url.port not in (None, PUERTO_PERMITIDO) or url.userinfo:
            raise Negado("host, esquema o puerto fuera de la lista permitida")
        path, query = url.path, url.query.decode()
        regla = next((r for r in RUTAS_PERMITIDAS if r[0].fullmatch(path) and r[1] == query), None)
        if regla is None:
            raise Negado(f"ruta no permitida: {path}")
        if regla[0] in _RUTAS_QUE_ESCRIBEN and not self._incluir_calculo:
            raise Negado(f"ruta que escribe, solo con --incluir-calculo: {path}")
        if self.pedidos >= MAX_REQUESTS:
            raise Infra(f"se alcanzó el tope de {MAX_REQUESTS} pedidos")
        self.pedidos += 1
        return super().send(request, **kwargs)


# ── invariantes (funciones puras: devuelven listas de textos, no tocan la red) ──────────────────────────────

def _numero_ok(v: Any) -> bool:
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0)


def invariantes_de_quote(q: dict) -> tuple[list[str], list[str]]:
    """(fallas, advertencias) de una fila de la lista."""
    fallas: list[str] = []
    avisos: list[str] = []
    qid = q.get("id")
    estado = q.get("status")
    if estado not in ESTADOS:
        fallas.append(f"{qid}: status inválido ({estado!r})")
    for campo in ("total_ars", "total_usd"):
        if not _numero_ok(q.get(campo)):
            fallas.append(f"{qid}: {campo} no es None ni un número finito ≥ 0")
    if estado == "sent":
        loc = q.get("localidad")
        if not (isinstance(loc, str) and loc.strip() and loc.strip() != "—"):
            avisos.append(f"{qid}: enviado sin localidad (la regla la decide el dueño)")
    return fallas, avisos


_MONTO = re.compile(r"^(?:\$|USD )(-?)(\d+|\d{1,3}(?:\.\d{3})+)(?:,(\d+))?$")


def parsear_monto(texto: Any) -> float | None:
    """'$1.234,56' → 1234.56 · 'USD 1.234' → 1234.0. None si no es un monto (p. ej. '—'). Nunca devuelve NaN/inf."""
    if not isinstance(texto, str):
        return None
    m = _MONTO.match(texto.strip())
    if not m:
        return None
    n = float(m.group(2).replace(".", "") + ("." + m.group(3) if m.group(3) else ""))
    return -n if m.group(1) else n


def invariantes_de_calculo(c: dict, estado_quote: str | None) -> tuple[list[str], list[str]]:
    fallas: list[str] = []
    avisos: list[str] = []
    qid = c.get("quoteId")
    if c.get("status") not in ("pending", "ok", "error"):
        fallas.append(f"{qid}: /calculation con status inválido ({c.get('status')!r})")
    plazo = ((c.get("datosPdf") or {}).get("plazo"))
    if estado_quote == "sent" and not (isinstance(plazo, str) and plazo.strip()):
        fallas.append(f"{qid}: enviado sin plazo")
    if c.get("status") != "ok":
        return fallas, avisos
    totales = c.get("totals") or {}
    parsed: dict[str, float | None] = {}
    for moneda in ("ars", "usd"):
        txt = (totales.get(moneda) or {}).get("value")
        v = parsear_monto(txt)
        parsed[moneda] = v
        if v is None:
            fallas.append(f"{qid}: status ok pero totals.{moneda}.value no es un monto ({txt!r})")
        elif v < 0:
            fallas.append(f"{qid}: totals.{moneda}.value negativo")
    lineas = [ln for ln in (c.get("lines") or []) if isinstance(ln, dict)]
    suma_ars = 0.0
    for ln in lineas:
        t = ln.get("total")
        if not _numero_ok(t):
            fallas.append(f"{qid}: línea {ln.get('key')} con total inválido")
            continue
        if ln.get("section") in ("mo", "flete") and not ln.get("deleted"):
            suma_ars += float(t or 0)
    # [H] el total ARS incluye al menos mano de obra + flete: nunca puede ser menor que sus líneas (±1 de redondeo).
    if parsed["ars"] is not None and parsed["ars"] + 1 < suma_ars:
        fallas.append(f"{qid}: totals.ars.value menor que la suma de sus líneas de MO y flete")
    return fallas, avisos


def _buscar_desactualizado(nodo: Any, id_consultado: str, salida: list[str]) -> None:
    if isinstance(nodo, dict):
        if nodo.get("calculo_desactualizado"):
            salida.append(str(nodo.get("id") or id_consultado))
        for v in nodo.values():
            _buscar_desactualizado(v, id_consultado, salida)
    elif isinstance(nodo, list):
        for v in nodo:
            _buscar_desactualizado(v, id_consultado, salida)


def invariantes_de_pedido(p: Any, id_consultado: str, estados: dict[str, str]) -> list[str]:
    if not isinstance(p, dict):
        return [f"{id_consultado}: /pedido no devolvió un objeto"]
    marcados: list[str] = []
    _buscar_desactualizado(p, id_consultado, marcados)
    return [f"{qid}: enviado con calculo_desactualizado" for qid in dict.fromkeys(marcados) if estados.get(qid) == "sent"]


# ── ejecución ───────────────────────────────────────────────────────────────────────────────────────────────

def validar_base_url(base_url: str) -> str:
    u = urlsplit(base_url)
    if u.scheme != "https" or u.hostname != HOST_PERMITIDO or u.port not in (None, PUERTO_PERMITIDO) \
            or u.username or u.password or u.path not in ("", "/") or u.query or u.fragment:
        raise Negado("la URL base no es la de producción permitida (host, https y puerto 443)")
    return f"https://{HOST_PERMITIDO}"


def plan(incluir_calculo: bool) -> list[str]:
    por_quote = ["GET /api/quotes/{id}/pedido"] + (["GET /api/quotes/{id}/calculation"] if incluir_calculo else [])
    return (["GET /health", f"GET /api/quotes?limit={LIMITE_LISTA}&offset=0"]
            + [f"{r}  (hasta agotar el tope, por cada presupuesto)" for r in por_quote])


def _get_json(cliente: ClienteSoloLectura, path: str, params: dict | None = None, *, ok_404: bool = False):
    try:
        r = cliente.get(path, params=params)
    except (Negado, Infra):
        raise
    except httpx.HTTPError as e:  # solo el nombre de la clase: nada de URLs ni headers
        raise Infra(f"{path}: {type(e).__name__}") from None
    if r.status_code == 404 and ok_404:
        return None
    if r.status_code in (401, 403):
        raise Infra(f"{path}: {r.status_code} (token inválido o vencido)")
    if r.status_code != 200:
        raise Infra(f"{path}: respondió {r.status_code}")
    try:
        return r.json()
    except ValueError:
        raise Infra(f"{path}: la respuesta no es JSON") from None


def correr(base_url: str, token: str, incluir_calculo: bool, transport=None, salida: Callable[[str], None] = print) -> int:
    fallas: list[str] = []
    avisos: list[str] = []
    cliente = ClienteSoloLectura(base_url, token, incluir_calculo=incluir_calculo, transport=transport)
    try:
        try:
            salud = _get_json(cliente, "/health")
            if not isinstance(salud, dict) or salud.get("status") != "ok":
                raise Infra("/health no dice ok")
            lista = _get_json(cliente, "/api/quotes", {"limit": LIMITE_LISTA, "offset": 0})
            if not isinstance(lista, list):
                raise Infra("/api/quotes no devolvió una lista")
            quotes = [q for q in lista if isinstance(q, dict)]
            salida(f"lista: {len(quotes)} presupuestos")
            estados: dict[str, str] = {}
            for q in quotes:
                f, a = invariantes_de_quote(q)
                fallas += f
                avisos += a
                if isinstance(q.get("id"), str) and isinstance(q.get("status"), str):
                    estados[q["id"]] = q["status"]
            elegibles = sorted((q for q in quotes if isinstance(q.get("id"), str) and re.fullmatch(_ID, q["id"])),
                               key=lambda q: _ORDEN_ESTADO.get(q.get("status"), 9))
            costo = 2 if incluir_calculo else 1
            revisados = 0
            for q in elegibles:
                if cliente.pedidos + costo > MAX_REQUESTS:
                    break
                qid = q["id"]
                fallas += invariantes_de_pedido(_get_json(cliente, f"/api/quotes/{qid}/pedido", ok_404=True) or {}, qid, estados)
                if incluir_calculo:
                    c = _get_json(cliente, f"/api/quotes/{qid}/calculation", ok_404=True)
                    if isinstance(c, dict):
                        f, a = invariantes_de_calculo(c, q.get("status"))
                        fallas += f
                        avisos += a
                revisados += 1
            salida(f"revisados a fondo: {revisados} de {len(elegibles)} · pedidos hechos: {cliente.pedidos}/{MAX_REQUESTS}")
        except Infra as e:
            for f in fallas:
                salida(f"FALLA: {f}")
            salida(f"INFRA: {e}")
            return 2
    finally:
        cliente.close()
    for a in avisos:
        salida(f"ADVERTENCIA: {a}")
    for f in fallas:
        salida(f"FALLA: {f}")
    salida("RESULTADO: " + ("invariante roto" if fallas else "bien"))
    return 1 if fallas else 0


def main(argv: list[str] | None = None, env: dict | None = None, transport=None) -> int:
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description="Smoke de producción de solo lectura (ver el docstring del archivo).")
    ap.add_argument("--seco", action="store_true", help="muestra el plan; sin token, sin red, sin sockets")
    ap.add_argument("--incluir-calculo", action="store_true", help="también pide /calculation (guarda la marca del vigía)")
    ap.add_argument("--base-url", default=f"https://{HOST_PERMITIDO}", help="solo se acepta el host permitido")
    args = ap.parse_args(argv)
    try:
        base = validar_base_url(args.base_url)
        if args.seco:
            print(f"SECO: host {HOST_PERMITIDO}:{PUERTO_PERMITIDO} · tope {MAX_REQUESTS} pedidos · timeout {TIMEOUT:g} s · solo GET")
            for linea in plan(args.incluir_calculo):
                print("  " + linea)
            print("No se abrió ningún socket ni se pidió token.")
            return 0
        token = (env.get("MARBLE_SMOKE_TOKEN") or "").strip()
        if not token or re.search(r"\s", token):
            raise Negado("falta MARBLE_SMOKE_TOKEN (o tiene espacios): se niega a correr")
        return correr(base, token, args.incluir_calculo, transport=transport)
    except Negado as e:
        print(f"SE NEGÓ: {e}")
        return 3
    except Infra as e:
        print(f"INFRA: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
