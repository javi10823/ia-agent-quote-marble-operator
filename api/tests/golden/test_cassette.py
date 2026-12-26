"""El propio cassette y los bloqueos de red (C1–C4): cada cosa mala se REGISTRA y el finalizer hace fallar el test,
aunque la app la haya tragado. Acá se usan cassettes mínimos armados en un directorio temporal."""
import json
import socket

import anthropic
import httpx
import pytest

from tests.golden import cassette as C
from tests.golden.conftest import comprobar


def _linea(operacion="desconocida", respuesta=None, veces=1, **kw):
    pedido = C.pedido_normalizado(operacion, {"model": "m", "max_tokens": 5, "temperature": 0, "system": "s",
                                                       "messages": [{"role": "user", "content": "hola"}], **kw})
    return {"clave": C.clave_de(pedido), "operacion": operacion, "veces": veces, "anonimizado": True,
            "respuesta": respuesta or {"content": [{"type": "text", "text": "hola"}], "stop_reason": "end_turn"},
            "request_normalizado": C.resumen(pedido)}


@pytest.fixture
def armar(registro, monkeypatch, tmp_path):
    """armar(nombre=[líneas]) escribe los .jsonl en un directorio temporal y carga el cassette."""
    monkeypatch.setattr(C, "CASOS_DIR", str(tmp_path))

    def _armar(**archivos):
        for nombre, lineas in archivos.items():
            (tmp_path / f"{nombre}.jsonl").write_text("\n".join(json.dumps(x) for x in lineas) + "\n", encoding="utf-8")
        c = C.Cassette(registro, list(archivos))
        C.instalar(monkeypatch, c, registro)
        return c
    return _armar


def _cliente():
    return anthropic.AsyncAnthropic(api_key="x")


async def _llamar(**kw):
    base = {"model": "m", "max_tokens": 5, "temperature": 0, "system": "s", "messages": [{"role": "user", "content": "hola"}]}
    return await _cliente().messages.create(**{**base, **kw})


def _declarar(registro, *, contiene):
    """El test DECLARA lo que esperaba ver registrado; si no está, falla. Lo demás queda para el finalizer."""
    visto = registro.tomar()
    assert any(contiene in v for v in visto), (contiene, visto)
    comprobar(registro)  # ya no queda nada: no lanza


async def test_c1_llamada_inesperada_se_registra_aunque_se_trague(armar, registro):
    armar(c=[_linea(messages=[{"role": "user", "content": "otra cosa"}])])
    with pytest.raises(C.CassetteError):
        await _llamar()                                   # clave distinta de la cargada
    assert any("FALTA en el cassette" in x and "LINEA_JSON" in x for x in registro.incidentes)
    with pytest.raises(pytest.fail.Exception):            # el finalizer lo haría fallar
        comprobar(registro)
    registro.tomar()
    registro.cassettes[0].consumidas.update({k: 1 for k in registro.cassettes[0].consumidas})  # para limpiar el test


async def test_c1_la_falta_de_un_llamado_que_la_app_traga_igual_falla(armar, registro):
    """brief_analyzer atrapa TODA excepción y sigue con un fallback: sin el registro, nadie se enteraría."""
    from app.modules.quote_engine.brief_analyzer import analyze_brief

    armar(c=[_linea(messages=[{"role": "user", "content": "otra cosa"}])])
    res = await analyze_brief("cocina 2 x 0,60 en rosario")
    assert res["extraction_method"] == "regex_fallback"   # la app siguió sin enterarse
    with pytest.raises(pytest.fail.Exception):
        comprobar(registro)
    registro.tomar()
    registro.cassettes[0].consumidas.update({k: 1 for k in registro.cassettes[0].consumidas})


async def test_c2_llamada_ausente_no_consumida_falla(armar, registro):
    armar(c=[_linea(), _linea(messages=[{"role": "user", "content": "dos"}])])
    await _llamar()                                       # solo se hace una de las dos
    with pytest.raises(pytest.fail.Exception) as e:
        comprobar(registro)
    assert "se consumió 0 de 1" in str(e.value)
    registro.cassettes[0].consumidas.update({k: 1 for k in registro.cassettes[0].consumidas})


async def test_c2_veces_exactas(armar, registro):
    armar(c=[_linea(veces=2)])
    await _llamar()
    with pytest.raises(pytest.fail.Exception) as e:       # se consumió 1 de 2
        comprobar(registro)
    assert "1 de 2" in str(e.value)
    await _llamar()
    comprobar(registro)


async def test_c3_llamada_duplicada_sobra(armar, registro):
    armar(c=[_linea(veces=1)])
    await _llamar()
    with pytest.raises(C.CassetteError):
        await _llamar()
    _declarar(registro, contiene="SOBRA una llamada")


async def test_c4_acceso_a_la_red_httpx_async(registro):
    with pytest.raises(C.CassetteError):
        async with httpx.AsyncClient() as c:
            await c.get("https://example.com")
    _declarar(registro, contiene="httpx.AsyncHTTPTransport")


def test_c4_acceso_a_la_red_httpx_sync(registro):
    with pytest.raises(C.CassetteError):
        httpx.get("https://example.com")
    _declarar(registro, contiene="httpx.HTTPTransport")


def test_c4_acceso_a_la_red_socket(registro):
    with pytest.raises(C.CassetteError):
        socket.create_connection(("127.0.0.1", 9), timeout=1)
    _declarar(registro, contiene="socket.connect")


async def test_c4_acceso_a_la_red_del_sdk_sin_pasar_por_messages(registro):
    """Cualquier otra llamada del SDK (no `messages`) también queda bloqueada."""
    with pytest.raises(C.CassetteError):
        await _cliente().get("/v1/models", cast_to=httpx.Response)
    _declarar(registro, contiene="AsyncAPIClient.request")


def test_c4_el_sdk_sincrono_no_existe_para_el_doble(registro):
    with pytest.raises(C.CassetteError):
        anthropic.Anthropic(api_key="x").messages.create(model="m", max_tokens=5, messages=[{"role": "user", "content": "hola"}])
    _declarar(registro, contiene="SÍNCRONA")


async def test_llamada_sin_cassette_cargado_se_registra(registro):
    with pytest.raises(C.CassetteError):
        await _llamar()
    _declarar(registro, contiene="SIN cassette")


async def test_el_stream_se_empareja_y_entrega_eventos_y_mensaje_final(armar, registro):
    armar(c=[_linea(respuesta={"content": [{"type": "text", "text": "listo"},
                                           {"type": "tool_use", "id": "t1", "name": "calculate_quote", "input": {"a": 1}}],
                               "stop_reason": "tool_use"})])
    async with _cliente().messages.stream(model="m", max_tokens=5, temperature=0, system="s",
                                          messages=[{"role": "user", "content": "hola"}]) as s:
        eventos = [e async for e in s]
        final = await s.get_final_message()
    assert [e.type for e in eventos] == ["content_block_start", "content_block_delta", "content_block_start"]
    assert eventos[1].delta.text == "listo" and eventos[2].content_block.name == "calculate_quote"
    assert final.stop_reason == "tool_use" and final.content[1].input == {"a": 1}
    comprobar(registro)


async def test_el_stream_sin_clave_registra_la_falta(armar, registro):
    armar(c=[_linea(messages=[{"role": "user", "content": "otra"}])])
    with pytest.raises(C.CassetteError):
        async with _cliente().messages.stream(model="m", max_tokens=5, temperature=0, system="s",
                                              messages=[{"role": "user", "content": "hola"}]):
            pass
    _declarar_falta = registro.tomar()
    assert any("FALTA en el cassette" in x for x in _declarar_falta)
    registro.cassettes[0].consumidas.update({k: 1 for k in registro.cassettes[0].consumidas})


async def test_se_empareja_por_clave_no_por_orden(armar, registro):
    armar(c=[_linea(messages=[{"role": "user", "content": "uno"}], respuesta={"content": [{"type": "text", "text": "R1"}], "stop_reason": "end_turn"}),
             _linea(messages=[{"role": "user", "content": "dos"}], respuesta={"content": [{"type": "text", "text": "R2"}], "stop_reason": "end_turn"})])
    r2 = await _llamar(messages=[{"role": "user", "content": "dos"}])      # al revés del orden del archivo
    r1 = await _llamar(messages=[{"role": "user", "content": "uno"}])
    assert (r1.content[0].text, r2.content[0].text) == ("R1", "R2")
    comprobar(registro)


def test_misma_clave_con_otra_respuesta_falla_al_cargar(registro, monkeypatch, tmp_path):
    monkeypatch.setattr(C, "CASOS_DIR", str(tmp_path))
    a = _linea(respuesta={"content": [{"type": "text", "text": "A"}], "stop_reason": "end_turn"})
    b = {**a, "respuesta": {"content": [{"type": "text", "text": "B"}], "stop_reason": "end_turn"}}
    (tmp_path / "x.jsonl").write_text(json.dumps(a) + "\n", encoding="utf-8")
    (tmp_path / "y.jsonl").write_text(json.dumps(b) + "\n", encoding="utf-8")
    with pytest.raises(C.CassetteError, match="DOS respuestas distintas"):
        C.Cassette(registro, ["x", "y"])


def test_una_linea_sin_anonimizar_no_carga(registro, monkeypatch, tmp_path):
    monkeypatch.setattr(C, "CASOS_DIR", str(tmp_path))
    (tmp_path / "x.jsonl").write_text(json.dumps({**_linea(), "anonimizado": False}) + "\n", encoding="utf-8")
    with pytest.raises(C.CassetteError, match="anonimizado"):
        C.Cassette(registro, ["x"])


def test_la_clave_cambia_con_system_cantidades_y_saltos_de_linea_pero_no_con_uuid_ni_fechas():
    base = {"model": "m", "max_tokens": 5, "temperature": 0, "system": "regla A", "messages": [{"role": "user", "content": "12 mesadas\nde 1,50"}]}
    k = lambda **kw: C.clave_de(C.pedido_normalizado("desconocida", {**base, **kw}))  # noqa: E731
    assert k() != k(system="regla B")                                                      # el system es parte de la clave
    assert k() != k(messages=[{"role": "user", "content": "1 mesadas\nde 1,50"}])          # una cantidad
    assert k() != k(messages=[{"role": "user", "content": "12 mesadas de 1,50"}])          # un salto de línea
    assert k() != k(temperature=1) and k() != k(max_tokens=6) and k() != k(tools=[{"name": "t"}])
    uu = lambda u, f: k(messages=[{"role": "user", "content": f"id {u} del {f}"}])  # noqa: E731
    assert uu("11111111-2222-3333-4444-555555555555", "18.12.2026") == uu("99999999-8888-7777-6666-000000000000", "2027-01-02")
    assert k(messages=[{"role": "user", "content": [{"type": "text", "text": "a", "cache_control": {"type": "ephemeral"}}]}]) == \
        k(messages=[{"role": "user", "content": [{"type": "text", "text": "a"}]}])
    img = lambda d: k(messages=[{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": d}}]}])  # noqa: E731
    assert img("AAA") != img("BBB")                                                        # huella de adjuntos


def test_los_cassettes_estan_anonimizados():
    """Ningún email, teléfono ni CUIT en los casos (ni en lo que se le manda al modelo ni en lo que contesta)."""
    import glob
    import re
    patrones = {"email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "cuit": re.compile(r"\b\d{2}-\d{8}-\d\b"),
                "telefono": re.compile(r"(?<![\d,.])(?:\+?54\s?9?\s?)?(?:\(?0?\d{2,4}\)?[\s-]?)?\d{3,4}[\s-]?\d{4}(?![\d,.])")}
    archivos = glob.glob(C.CASOS_DIR + "/*.jsonl")
    assert archivos
    for ruta in archivos:
        for n, linea in enumerate(open(ruta, encoding="utf-8"), 1):
            d = json.loads(linea)
            assert d["anonimizado"] is True
            texto = json.dumps({"r": d["respuesta"], "q": d["request_normalizado"]["messages"]}, ensure_ascii=False)
            for nombre, pat in patrones.items():
                assert not pat.search(texto), f"{ruta}:{n} tiene un {nombre}: {pat.search(texto).group(0)}"


def test_el_detector_de_datos_personales_detecta():
    import re
    assert re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", "escribime a juan@example.com")
    assert re.search(r"\b\d{2}-\d{8}-\d\b", "CUIT 20-12345678-9")
