"""Smoke de producción de solo lectura (scripts/smoke_produccion.py): todo con httpx.MockTransport, sin red ni sockets."""
from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path

import httpx
import pytest

_RUTA = Path(__file__).resolve().parents[1] / "scripts" / "smoke_produccion.py"
TOKEN = "tok-secreto-NO-DEBE-SALIR-0123456789"


@pytest.fixture(scope="module")
def sp():
    spec = importlib.util.spec_from_file_location("smoke_produccion", _RUTA)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["smoke_produccion"] = mod
    spec.loader.exec_module(mod)
    return mod


def _quote(i, status="sent", **kw):
    base = {"id": f"q{i}", "status": status, "total_ars": 1000.0, "total_usd": 50.0, "localidad": "Rosario"}
    base.update(kw)
    return base


def _calculo(qid="q1", ars="$1.500,00", usd="USD 50", plazo="30 días", lines=None, status="ok"):
    return {"quoteId": qid, "status": status, "totals": {"ars": {"value": ars, "meta": ""}, "usd": {"value": usd, "meta": ""}},
            "datosPdf": {"plazo": plazo}, "lines": lines if lines is not None else
            [{"key": "mo-0", "section": "mo", "total": 1000, "deleted": False},
             {"key": "mo-1", "section": "flete", "total": 500, "deleted": False}]}


class Servidor:
    """Transporte falso: registra cada pedido y responde según el path."""

    def __init__(self, quotes=None, calculo=None, pedido=None, health=None):
        self.pedidos: list[httpx.Request] = []
        self.quotes = [_quote(1)] if quotes is None else quotes
        self.calculo = calculo
        self.pedido = pedido if pedido is not None else {"vista": "vieja"}
        self.health = health or {"status": "ok"}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        p = req.url.path
        if p == "/health":
            return httpx.Response(200, json=self.health)
        if p == "/api/quotes":
            return httpx.Response(200, json=self.quotes)
        if p.endswith("/pedido"):
            return httpx.Response(200, json=self.pedido)
        if p.endswith("/calculation"):
            qid = p.split("/")[3]
            return httpx.Response(200, json=self.calculo or _calculo(qid))
        return httpx.Response(404)

    @property
    def transporte(self):
        return httpx.MockTransport(self)


def _correr(sp, srv, argv=(), env=None):
    env = {"MARBLE_SMOKE_TOKEN": TOKEN} if env is None else env
    return sp.main(list(argv), env=env, transport=srv.transporte)


def _cliente(sp, srv=None, **kw):
    return sp.ClienteSoloLectura(f"https://{sp.HOST_PERMITIDO}", TOKEN, transport=(srv or Servidor()).transporte, **kw)


# ── solo GET, host, token ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("metodo", ["POST", "PATCH", "DELETE", "PUT"])
def test_otros_metodos_lanzan_antes_de_enviar(sp, metodo):
    srv = Servidor()
    with pytest.raises(sp.Negado):
        _cliente(sp, srv).request(metodo, "/api/quotes/q1/pedido")
    assert srv.pedidos == []


def test_host_ajeno_se_niega(sp):
    srv = Servidor()
    assert _correr(sp, srv, ["--base-url", "https://otro.example.com"]) == 3
    assert srv.pedidos == []
    with pytest.raises(sp.Negado):
        _cliente(sp, srv).get("https://otro.example.com/health")
    assert srv.pedidos == []


@pytest.mark.parametrize("url", ["http://{h}", "https://{h}:8443", "https://user@{h}", "https://{h}/api"])
def test_esquema_puerto_userinfo_o_path_ajenos_se_niegan(sp, url):
    assert _correr(sp, Servidor(), ["--base-url", url.format(h=sp.HOST_PERMITIDO)]) == 3


def test_sin_token_se_niega(sp):
    srv = Servidor()
    assert _correr(sp, srv, env={}) == 3
    assert srv.pedidos == []


def test_el_token_no_aparece_en_la_salida(sp, capsys):
    srv = Servidor(quotes=[_quote(1, total_ars=-5)])
    _correr(sp, srv, ["--incluir-calculo"])
    sp.main([], env={"MARBLE_SMOKE_TOKEN": TOKEN}, transport=httpx.MockTransport(lambda r: httpx.Response(401)))

    def boom(r):
        raise httpx.ConnectError("falló", request=r)

    sp.main([], env={"MARBLE_SMOKE_TOKEN": TOKEN}, transport=httpx.MockTransport(boom))
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err and "Bearer" not in out.out + out.err
    assert srv.pedidos[0].headers["authorization"] == f"Bearer {TOKEN}"   # sí se manda: lo que no se hace es imprimirlo


def test_seco_no_hace_pedidos_ni_abre_sockets(sp, monkeypatch, capsys):
    srv = Servidor()

    def sin_sockets(*a, **k):
        raise AssertionError("abrió un socket")

    monkeypatch.setattr(socket, "socket", sin_sockets)
    monkeypatch.setattr(socket, "create_connection", sin_sockets)
    monkeypatch.setattr(socket, "getaddrinfo", sin_sockets)
    assert _correr(sp, srv, ["--seco"], env={}) == 0     # ni siquiera pide token
    assert srv.pedidos == []
    assert "GET /health" in capsys.readouterr().out


# ── rutas ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["/api/quotes/q1", "/api/quotes/check", "/api/quotes/q1/chat", "/api/quotes/../x/pedido",
                                  "/api/quotes/q1/pedido/x", "/api/auth/me"])
def test_rutas_fuera_de_la_lista_se_niegan(sp, path):
    srv = Servidor()
    with pytest.raises(sp.Negado):
        _cliente(sp, srv, incluir_calculo=True).get(path)
    assert srv.pedidos == []


def test_la_lista_solo_con_su_query_exacta(sp):
    with pytest.raises(sp.Negado):
        _cliente(sp).get("/api/quotes", params={"limit": 200, "offset": 0})


def test_calculation_escribe_la_marca_y_por_defecto_no_se_pide(sp):
    srv = Servidor()
    assert _correr(sp, srv) == 0
    assert not any(r.url.path.endswith("/calculation") for r in srv.pedidos)
    with pytest.raises(sp.Negado):
        _cliente(sp).get("/api/quotes/q1/calculation")
    srv2 = Servidor()
    assert _correr(sp, srv2, ["--incluir-calculo"]) == 0
    assert any(r.url.path.endswith("/calculation") for r in srv2.pedidos)


def test_todo_pedido_es_get_y_a_la_lista_blanca(sp):
    srv = Servidor(quotes=[_quote(i) for i in range(5)])
    _correr(sp, srv, ["--incluir-calculo"])
    assert srv.pedidos and all(r.method == "GET" and r.url.host == sp.HOST_PERMITIDO for r in srv.pedidos)


# ── tope de 25 ──────────────────────────────────────────────────────────────────────────────────────────────

def test_tope_de_25_pedidos(sp):
    srv = Servidor(quotes=[_quote(i) for i in range(40)])
    assert _correr(sp, srv) == 0
    assert len(srv.pedidos) == sp.MAX_REQUESTS
    srv2 = Servidor(quotes=[_quote(i) for i in range(40)])
    assert _correr(sp, srv2, ["--incluir-calculo"]) == 0
    assert len(srv2.pedidos) <= sp.MAX_REQUESTS


def test_el_cliente_lanza_en_el_pedido_26(sp):
    c = _cliente(sp)
    for _ in range(sp.MAX_REQUESTS):
        c.get("/health")
    with pytest.raises(sp.Infra):
        c.get("/health")


# ── invariantes ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("campo,valor", [("total_ars", -1), ("total_usd", float("nan")), ("total_ars", float("inf")),
                                         ("total_usd", "12"), ("total_ars", True)])
def test_total_invalido_hace_fallar(sp, campo, valor):
    f, _ = sp.invariantes_de_quote(_quote(1, **{campo: valor}))
    assert f


def test_total_negativo_da_exit_1_y_none_es_valido(sp):
    assert _correr(sp, Servidor(quotes=[_quote(1, total_ars=-1)])) == 1
    assert _correr(sp, Servidor(quotes=[_quote(1, total_ars=None, total_usd=None)])) == 0


def test_estado_invalido_hace_fallar(sp):
    assert _correr(sp, Servidor(quotes=[_quote(1, status="borrado")])) == 1


def test_enviado_sin_localidad_es_advertencia_no_falla(sp, capsys):
    assert _correr(sp, Servidor(quotes=[_quote(1, localidad="")])) == 0
    assert "ADVERTENCIA" in capsys.readouterr().out


def test_enviado_con_calculo_desactualizado_falla(sp):
    ped = {"presupuestos": [{"id": "q1", "calculo_desactualizado": True}]}
    assert _correr(sp, Servidor(pedido=ped)) == 1
    assert _correr(sp, Servidor(quotes=[_quote(1, status="draft")], pedido=ped)) == 0


def test_calculo_ok_con_total_no_parseable_o_incoherente_falla(sp):
    assert _correr(sp, Servidor(calculo=_calculo(ars="—")), ["--incluir-calculo"]) == 1
    assert _correr(sp, Servidor(calculo=_calculo(ars="$-3,00")), ["--incluir-calculo"]) == 1
    assert _correr(sp, Servidor(calculo=_calculo(ars="$900,00")), ["--incluir-calculo"]) == 1   # las líneas suman 1.500
    assert _correr(sp, Servidor(calculo=_calculo()), ["--incluir-calculo"]) == 0


def test_enviado_sin_plazo_falla_en_calculo(sp):
    assert _correr(sp, Servidor(calculo=_calculo(plazo="  ")), ["--incluir-calculo"]) == 1


def test_parsear_monto_es_estricto(sp):
    assert sp.parsear_monto("$1.234,56") == 1234.56
    assert sp.parsear_monto("USD 1.234") == 1234.0
    assert sp.parsear_monto("$-5,00") == -5.0
    for malo in ("—", "nan", "$nan", "USD inf", "1234", "$1,2,3", "", None, 5):
        assert sp.parsear_monto(malo) is None


# ── infraestructura ─────────────────────────────────────────────────────────────────────────────────────────

def test_infra_da_exit_2(sp):
    env = {"MARBLE_SMOKE_TOKEN": TOKEN}
    assert sp.main([], env=env, transport=httpx.MockTransport(lambda r: httpx.Response(500))) == 2
    redir = httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "https://x"}))
    assert sp.main([], env=env, transport=redir) == 2
    assert _correr(sp, Servidor(health={"status": "unhealthy"})) == 2


def test_el_proxy_del_entorno_no_se_usa(sp, monkeypatch):
    # un proxy del entorno vería el token: el cliente real (sin transporte falso) no debe montarlo
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.example:3128")
    c = sp.ClienteSoloLectura(f"https://{sp.HOST_PERMITIDO}", TOKEN)
    assert c._mounts == {} and c.trust_env is False and c.follow_redirects is False
    c.close()
