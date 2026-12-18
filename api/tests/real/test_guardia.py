"""Pruebas de la guardia de gasto y del runner. SDK doblado, archivo mensual temporal, red cerrada: no gastan nada.

Cada protección tiene su test; los mutantes (romper, ver fallar, restaurar) están en el README."""
from __future__ import annotations

import asyncio
import datetime as dt
import fnmatch
import json
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from anthropic.resources.messages import AsyncMessages

from tests.real import correr, entorno_real as ER, guardia as G

AHORA = lambda: dt.datetime(2026, 12, 18, 10, 0, 0)  # noqa: E731
KW = dict(model="claude-sonnet-4-6", max_tokens=8096, system="s", messages=[{"role": "user", "content": "hola"}])
CLAVE_OK = "sk-ant-api03-" + "a" * 20
ENV_OK = {"ANTHROPIC_API_KEY": CLAVE_OK}


class Usage:
    def __init__(self, entrada=1000, salida=500, lee=0, escribe=0):
        self.input_tokens, self.output_tokens = entrada, salida
        self.cache_read_input_tokens, self.cache_creation_input_tokens = lee, escribe


class Msg:
    def __init__(self, usage):
        self.usage = usage


class Error(Exception):
    def __init__(self, estado, texto="x"):
        super().__init__(texto)
        self.status_code = estado


@pytest.fixture
def archivo(tmp_path):
    return tmp_path / ".marble-real" / "gasto.json"


@pytest.fixture
def abrir(archivo):
    abiertas = []

    def _abrir(presupuesto=3.0, **k):
        g = G.Guardia.abrir(archivo, presupuesto, ahora=AHORA, dormir=lambda s: None, **k)
        abiertas.append(g)
        return g

    yield _abrir
    for g in abiertas:
        g.cerrar()


def sdk_doble(monkeypatch, g, respuestas):
    """Pone un SDK falso debajo de la guardia. `respuestas`: lista de Msg o excepciones, una por llamada."""
    visto = []

    async def create(self_, **kw):
        visto.append(kw)
        r = respuestas[min(len(visto), len(respuestas)) - 1]
        if len(visto) > 40:
            raise RuntimeError("reintentos sin límite")
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(AsyncMessages, "create", create)
    g.instalar(monkeypatch)
    return visto


def llamar(**kw):
    return asyncio.run(AsyncMessages.create(object(), **{**KW, **kw}))


# ── clave y permiso ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("env,gastar", [
    ({}, True), ({"ANTHROPIC_API_KEY": "x"}, True), ({"ANTHROPIC_API_KEY": "sk-test-fake-key"}, True),
    ({"ANTHROPIC_API_KEY": "abc123"}, True), (ENV_OK, False),
    ({**ENV_OK, "PYTEST_CURRENT_TEST": "t"}, True), ({**ENV_OK, "ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}, True),
    ({**ENV_OK, "ANTHROPIC_MODEL": "claude-sonnet-5-5"}, True)])
def test_se_niega_sin_permiso(env, gastar):
    with pytest.raises(G.Rechazo):
        G.verificar_permiso(env, gastar)


def test_con_permiso_devuelve_la_clave():
    assert G.verificar_permiso(ENV_OK, True) == CLAVE_OK
    assert G.verificar_permiso({**ENV_OK, "ANTHROPIC_BASE_URL": "https://api.anthropic.com"}, True) == CLAVE_OK


def test_main_se_niega_sin_gastar_y_con_clave_falsa(archivo, monkeypatch, capsys):
    monkeypatch.setattr(G, "ruta_gasto", lambda *a: archivo)
    assert correr.main(["--casos", "C2"], env=ENV_OK) == 3
    assert correr.main(["--gastar"], env={"ANTHROPIC_API_KEY": "x"}) == 3
    assert not archivo.exists()          # ni siquiera se tocó el archivo mensual


# ── tope por corrida ─────────────────────────────────────────────────────────────────────────────────────────

def test_la_tercera_llamada_no_sale(abrir, monkeypatch):
    g = abrir(0.30)
    visto = sdk_doble(monkeypatch, g, [Msg(Usage(0, 8096))])      # cada vuelta cuesta 8096 x 15 / 1e6 = 0,1214
    llamar(); llamar()
    with pytest.raises(G.PresupuestoAgotado):
        llamar()
    assert len(visto) == 2 and g.agotada
    assert g.gastado == pytest.approx(0.24288, abs=1e-5)


def test_reserva_justa_en_el_borde_si_entra(abrir, monkeypatch):
    kw = {**KW}
    g = abrir(G.estimar_reserva(kw))          # el tope es exactamente la reserva: entra (no es «mayor que»)
    visto = sdk_doble(monkeypatch, g, [Msg(Usage(10, 10))])
    llamar()
    assert len(visto) == 1


def test_cobra_lo_real_y_no_la_reserva(abrir, monkeypatch):
    g = abrir()
    sdk_doble(monkeypatch, g, [Msg(Usage(1000, 500))])
    llamar()
    assert g.gastado == pytest.approx(0.0105)         # (1000 x 3 + 500 x 15) / 1e6, a mano
    assert g.en_vuelo == 0 and g.llamadas[0]["entrada"] == 1000


def test_reserva_del_peor_caso(abrir):
    # system de 2998 letras = 3000 caracteres en JSON, más 2 + 2 de tools y messages vacíos = 3004 -> 1002 tokens a 3,75 + 8096 a 15
    kw = {"model": "claude-sonnet-4-6", "max_tokens": 8096, "system": "x" * 2998}
    assert G.estimar_reserva(kw) == pytest.approx((1002 * 3.75 + 8096 * 15) / 1e6, abs=1e-5)
    assert G.estimar_reserva({"model": "claude-haiku-4-5-20251001", "max_tokens": 900, "messages": []}) > 900 * 5 / 1e6


def test_tope_por_caso_en_llamadas_y_en_dolares(abrir, monkeypatch):
    g = abrir()
    visto = sdk_doble(monkeypatch, g, [Msg(Usage(0, 5))])
    g.iniciar_caso("c")
    for _ in range(G.MAX_LLAMADAS_CASO):
        llamar(max_tokens=10)
    with pytest.raises(G.PresupuestoAgotado):
        llamar(max_tokens=10)
    assert len(visto) == G.MAX_LLAMADAS_CASO and g.caso_cortado and not g.agotada
    g.iniciar_caso("d")
    sdk_doble(monkeypatch, g, [Msg(Usage(0, 19000))])        # 0,285 por vuelta: la tercera pasaría de 0,60
    llamar(max_tokens=19000); llamar(max_tokens=19000)
    with pytest.raises(G.PresupuestoAgotado):
        llamar(max_tokens=19000)


def test_modelo_no_permitido(abrir, monkeypatch):
    g = abrir()
    visto = sdk_doble(monkeypatch, g, [Msg(Usage())])
    for m in ("claude-opus-4-6", "claude-sonnet-5-5"):
        g.iniciar_caso(m)
        with pytest.raises(G.PresupuestoAgotado):
            llamar(model=m)
    g.iniciar_caso("h")
    llamar(model="claude-haiku-4-5-20251001")
    assert len(visto) == 1


# ── tope mensual, en vuelo, lock ─────────────────────────────────────────────────────────────────────────────

def _escribir(archivo, **m):
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps({"2026-12": m, "2026-11": {"usd": 14.9}}))


def test_mes_casi_gastado_se_niega(archivo, abrir):
    _escribir(archivo, usd=14.8)
    with pytest.raises(G.Rechazo):
        abrir()


def test_tope_efectivo_es_lo_que_queda_del_mes(archivo, abrir):
    _escribir(archivo, usd=14.0)
    assert abrir(3.0).tope_corrida == pytest.approx(1.0)


def test_reserva_colgada_cuenta_como_gastada(archivo, abrir):
    _escribir(archivo, usd=14.0, en_vuelo=0.6)
    with pytest.raises(G.Rechazo):
        abrir()
    _escribir(archivo, usd=1.0, en_vuelo=0.2)
    g = abrir()
    assert json.loads(archivo.read_text())["2026-12"]["usd"] == pytest.approx(1.2)


def test_archivo_ilegible_se_niega(archivo, abrir):
    archivo.parent.mkdir(parents=True)
    archivo.write_text("{no es json")
    with pytest.raises(G.Rechazo):
        abrir()


def test_la_reserva_queda_anotada_antes_de_llamar(archivo, abrir, monkeypatch):
    g = abrir()
    en_el_archivo = []

    async def create(self_, **kw):
        en_el_archivo.append(json.loads(archivo.read_text())["2026-12"]["en_vuelo"])
        return Msg(Usage(10, 10))

    monkeypatch.setattr(AsyncMessages, "create", create)
    g.instalar(monkeypatch)
    llamar()
    assert en_el_archivo[0] > 0 and json.loads(archivo.read_text())["2026-12"]["en_vuelo"] == 0


def test_segunda_corrida_se_niega(abrir):
    abrir()
    with pytest.raises(G.Rechazo, match="otra corrida"):
        abrir()


def test_se_puede_correr_de_nuevo_tras_cerrar(abrir):
    g = abrir()
    g.cerrar()
    abrir()


# ── red ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _red(monkeypatch, **k):
    incidentes = []
    ips = ER.cerrar_red_salvo_anthropic(monkeypatch, incidentes.append, **k)
    return incidentes, ips


def _transporte(request):
    return httpx.Response(200, request=request)


def test_hosts_ajenos_bloqueados_y_anthropic_pasa(monkeypatch):
    async def falso(self, request):
        return httpx.Response(200, request=request)

    incidentes, _ = _red(monkeypatch, transporte=falso)
    t = httpx.AsyncHTTPTransport()

    async def pedir(url, metodo="POST"):
        return await t.handle_async_request(httpx.Request(metodo, url))

    assert asyncio.run(pedir("https://api.anthropic.com/v1/messages")).status_code == 200
    for malo in ("https://example.com/v1/messages", "http://api.anthropic.com/v1/messages",
                 "https://api.anthropic.com:8443/v1/messages", "https://api.anthropic.com/v1/messages/batches",
                 "https://api.anthropic.com/v1/organizations"):
        with pytest.raises(ER.RedBloqueada):
            asyncio.run(pedir(malo))
    assert len(incidentes) == 5


def test_sockets_y_dns_ajenos_bloqueados(monkeypatch):
    conectados = []
    fake_dns = lambda host, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.7", 443))]  # noqa: E731
    incidentes, ips = _red(monkeypatch, getaddrinfo=fake_dns, conectar=lambda s, a: conectados.append(a))
    s = socket.socket()
    with pytest.raises(ER.RedBloqueada):
        s.connect(("1.2.3.4", 80))
    with pytest.raises(ER.RedBloqueada):
        socket.getaddrinfo("example.com", 443)
    socket.getaddrinfo("api.anthropic.com", 443)
    s.connect(("203.0.113.7", 443))               # la IP que resolvió api.anthropic.com sí
    assert conectados == [("203.0.113.7", 443)] and ips == {"203.0.113.7"} and len(incidentes) == 2
    s.close()


def test_un_proxy_falla_cerrado(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    with pytest.raises(ER.RedBloqueada):
        ER.cerrar_red_salvo_anthropic(monkeypatch, lambda m: None)


def test_el_transporte_sincrono_sigue_bloqueado(monkeypatch):
    _red(monkeypatch)
    with pytest.raises(ER.RedBloqueada):
        httpx.HTTPTransport().handle_request(httpx.Request("GET", "https://api.anthropic.com/v1/messages"))


def test_el_sdk_no_reintenta_solo(monkeypatch):
    import anthropic

    ER.sin_reintentos_del_sdk(monkeypatch)
    assert anthropic.AsyncAnthropic(api_key="x").max_retries == 0


# ── 429 / crédito / stream ───────────────────────────────────────────────────────────────────────────────────

def test_dos_429_y_despues_ok_son_tres_intentos(abrir, monkeypatch):
    g = abrir()
    visto = sdk_doble(monkeypatch, g, [Error(429), Error(529), Msg(Usage())])
    assert llamar().usage.input_tokens == 1000
    assert len(visto) == 3 and not g.infra and g.limites_seguidos == 0


def test_429_sin_fin_termina_en_infra(abrir, monkeypatch):
    g = abrir()
    visto = sdk_doble(monkeypatch, g, [Error(429)])
    with pytest.raises(Error):
        llamar()
    assert len(visto) == 3 and g.infra and g.gastado == 0
    with pytest.raises(G.CorridaCortada):
        llamar()
    assert len(visto) == 3


def test_error_de_credito_corta_al_instante(abrir, monkeypatch):
    g = abrir()
    visto = sdk_doble(monkeypatch, g, [Error(400, "Your credit balance is too low")])
    with pytest.raises(Error):
        llamar()
    assert g.infra and len(visto) == 1
    with pytest.raises(G.CorridaCortada):
        llamar()


class _Flujo:
    def __init__(self, msg, falla=False):
        self.msg, self.falla = msg, falla

    def __aiter__(self):
        async def _g():
            yield 1
        return _g()

    async def get_final_message(self):
        if self.falla:
            raise RuntimeError("cortado")
        return self.msg


class _Manager:
    def __init__(self, flujo, error=None):
        self.flujo, self.error = flujo, error

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self.flujo

    async def __aexit__(self, *a):
        return False


def _stream(abrir, monkeypatch, manager):
    g = abrir()
    monkeypatch.setattr(AsyncMessages, "stream", lambda self_, **kw: manager)
    g.instalar(monkeypatch)

    async def usar(final=True):
        async with AsyncMessages.stream(object(), **KW) as s:
            async for _ in s:
                pass
            if final:
                return await s.get_final_message()
    return g, usar


def test_stream_cobra_lo_real_en_el_mensaje_final(abrir, monkeypatch):
    g, usar = _stream(abrir, monkeypatch, _Manager(_Flujo(Msg(Usage(1000, 500)))))
    asyncio.run(usar())
    assert g.gastado == pytest.approx(0.0105) and g.en_vuelo == 0


def test_stream_que_falla_tras_abrirse_cobra_la_reserva(abrir, monkeypatch):
    g, usar = _stream(abrir, monkeypatch, _Manager(_Flujo(None, falla=True)))
    with pytest.raises(RuntimeError):
        asyncio.run(usar())
    assert g.gastado == pytest.approx(G.estimar_reserva(KW)) and g.en_vuelo == 0


def test_stream_429_no_cobra_y_cuenta_para_cortar(abrir, monkeypatch):
    g, usar = _stream(abrir, monkeypatch, _Manager(None, error=Error(429)))
    for _ in range(3):
        with pytest.raises(Error):
            asyncio.run(usar())
    assert g.gastado == 0 and g.infra


# ── reporte, seguridad de los briefs, recolección, --seco ────────────────────────────────────────────────────

def test_el_reporte_se_escribe_sin_claves(tmp_path):
    ruta = tmp_path / "r.md"
    n = G.escribir_reporte(ruta, f"hola {CLAVE_OK} y sk-ant-otra-clave-larga y {'y' * 12}", CLAVE_OK)
    txt = ruta.read_text()
    assert n == 2 and "sk-ant" not in txt and CLAVE_OK not in txt and "[CLAVE]" in txt


def test_el_reporte_con_clave_corta_no_se_escribe(tmp_path):
    with pytest.raises(G.Rechazo):
        G.escribir_reporte(tmp_path / "r.md", "sk-ant-abc")
    assert not (tmp_path / "r.md").exists()


def test_los_briefs_no_traen_datos_personales():
    import re
    from tests.golden.esperados import caso1, caso2, caso4, caso5
    from tests.real import casos, casos_meta

    for modulo in (casos, casos_meta):
        fuente = Path(modulo.__file__).read_text(encoding="utf-8")
        assert not re.search(r"\w@\w", fuente) and not re.search(r"\d{7,}", fuente) and "sk-ant" not in fuente
    briefs = [casos.BRIEF_C6, casos.BRIEF_B1, casos.BRIEF_B2, casos.BRIEF_B3, casos_meta.BRIEF_BANO_PRIMERO,
              casos_meta.BRIEF_MATERIAL_PRIMERO, caso1.BRIEF, caso2.BRIEF, caso4.BRIEF_CHIP_AMBIENTE,
              caso4.BRIEF_SIN_LOCALIDAD, caso4.BRIEF_CON_OBRA, caso5.BRIEF, caso5.BRIEF_UNA]
    for b in briefs:
        for nombre in re.findall(r"(?:Cliente|Constructora|Obra): ([^·\n]*)", b):
            assert nombre.strip() in ("Cliente Prueba", "Constructora Prueba", "Edificio Prueba", "Casa Prueba", ""), nombre


def test_pytest_solo_recoge_los_tests_de_la_guardia():
    aqui = Path(__file__).parent
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", str(aqui)],
                         capture_output=True, text=True, cwd=aqui.parent.parent, timeout=120).stdout
    archivos = {l.split("::")[0].split("/")[-1] for l in out.splitlines() if "::" in l}
    assert archivos == {"test_guardia.py", "test_casos_con_cassette.py"}, archivos
    import tests.real.conftest as c

    for f in aqui.glob("*.py"):
        if f.name.startswith(("test_", "__")) or f.name == "conftest.py":
            continue
        assert any(fnmatch.fnmatch(f.name, p) for p in c.collect_ignore_glob), f"{f.name} no está en collect_ignore_glob"


def test_seco_no_pide_clave_ni_toca_la_red_ni_el_archivo(archivo, monkeypatch, capsys):
    def no(*a, **k):
        raise AssertionError("--seco tocó la red")

    monkeypatch.setattr(socket.socket, "connect", no)
    monkeypatch.setattr(G, "ruta_gasto", lambda *a: archivo)
    assert correr.main(["--seco"], env={}) == 0
    out = capsys.readouterr().out
    assert "MODO SECO" in out and "Costo estimado" in out and not archivo.exists()
