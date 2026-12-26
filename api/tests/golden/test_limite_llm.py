"""Robustez del límite del modelo (R1–R7): lo que el modelo contesta mal NUNCA termina en un importe falso.

Brief mínimo: UNA cocina en granito gris mara, en Rosario. El esperado es siempre el mismo: o el operador ve «falta la
medida» / una aclaración y NO hay importe, o el importe sale del despiece confirmado (no de lo que escribió el modelo)."""
import pytest

from tests.golden import flujo as F
from tests.golden.procedencia import piezas_guardadas
from tests.pedido_fixtures import releer

from tests.golden.limite_comun import BRIEF, PASO2, hasta_el_calculo, sin_importe


async def _leer_roto(client, golden, monkeypatch, db_engine, cassette):
    c = golden(cassette)
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, BRIEF)
    ped = await F.pedido(client, raiz)
    qid = F.letras(ped)["A"]
    assert piezas_guardadas(await F.bd_de(db_engine, qid)) == []        # ninguna medida guardada
    pieza = ped["ambientes"][0]["piezas"]
    assert pieza and all(p["falta_medida"] for p in pieza), pieza        # «falta la medida»
    r = await F.confirmar_paso2(client, raiz, PASO2, {"cliente": "Cliente Prueba"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pedido_incompleto"
    assert "falta_medida" in {f["code"] for f in r.json()["detail"]["faltantes"]}
    await sin_importe(db_engine, qid)
    assert not [e for e in c.entradas.values() if e["operacion"] == "agent.stream_chat"]   # ninguna vuelta del agente
    return c


async def test_r1_lectura_con_json_roto_reintenta_tres_veces_y_pide_la_medida(client, golden, mundo, monkeypatch, db_engine):
    c = await _leer_roto(client, golden, monkeypatch, db_engine, "r1")
    assert sum(e["veces"] for e in c.entradas.values() if e["operacion"] == "text_parser._parse_measurements_una_vez") == 3


async def test_r2_largo_como_texto_no_es_una_medida(client, golden, mundo, monkeypatch, db_engine):
    await _leer_roto(client, golden, monkeypatch, db_engine, "r2")


async def test_r3_respuesta_sin_pieces_pide_la_medida(client, golden, mundo, monkeypatch, db_engine):
    await _leer_roto(client, golden, monkeypatch, db_engine, "r3")


BRIEF_DOS_MATERIALES = ("Cliente: Cliente Prueba · Plazo: 30 días\n"
                        "cocina 2,60 x 0,60 e isla 2 x 1 en silestone blanco norte y baño vanitory 1,20 x 0,50 en granito negro brasil, en rosario")


async def test_r4_reparto_invalido_del_modelo_pide_aclaracion_y_no_cotiza_el_bano_con_el_material_de_la_cocina(client, golden, mundo, monkeypatch, db_engine):
    """El modelo contesta un reparto que no cierra (un renglón que no existe y el baño sin asignar). Antes caía a «un solo
    ambiente con todo el brief» y el baño se cotizaba en Silestone. Ahora: aclaración y NADA cotizado."""
    c = golden("r4")
    F.zona_con_flete(monkeypatch)
    qid = (await client.post("/api/quotes")).json()["id"]
    eventos = await F.chat(client, qid, BRIEF_DOS_MATERIALES)
    texto = " ".join(e["content"] for e in eventos if e["type"] == "text")
    assert "No pude separar el pedido" in texto and eventos[-1]["type"] == "done"
    q = await releer(db_engine, qid)
    bd = q.quote_breakdown or {}
    assert "dual_read_result" not in bd and not q.material and not q.total_ars and not q.total_usd
    assert all(e["operacion"] == "brief_splitter._call_llm" for e in c.entradas.values())   # no se leyó ninguna medida
    assert not any(p[0] == "Vanitory" for p in piezas_guardadas(bd))


# ── unitarios del reparto (sin modelo: el reparto llega por un `llm` de mentira) ──

def _llm(respuesta=None, error=None):
    async def _f(numerado):
        if error:
            raise error
        return respuesta
    return _f


async def test_r4_un_reparto_de_una_sola_seccion_con_todo_es_un_pedido_de_un_material_no_un_error(monkeypatch):
    from app.modules.quote_engine import brief_splitter as bs

    sp = await bs.split_pedido(BRIEF_DOS_MATERIALES, _llm({"comun": [0], "secciones": [{"nombre": "Todo", "material": "Silestone", "lineas": [1, 2, 3]}]}))
    assert sp is not None and len(sp.secciones) == 1          # no lanza: una sección que cubre todo es válida


async def test_r4_json_roto_o_error_de_red_del_modelo(monkeypatch):
    import json

    from app.modules.quote_engine import brief_splitter as bs

    with pytest.raises(bs.RepartoInvalido):                    # contestó algo ilegible: se aclara
        await bs.split_pedido(BRIEF_DOS_MATERIALES, _llm(error=json.JSONDecodeError("roto", "{", 1)))
    sp = await bs.split_pedido(BRIEF_DOS_MATERIALES, _llm(error=RuntimeError("timeout")))
    assert sp is not None and len(sp.secciones) == 1           # el modelo no contestó (red): sigue como antes (riesgo documentado)


def test_r4_reparto_invalido_detecta_renglon_inexistente_y_renglon_sin_grupo():
    from app.modules.quote_engine.brief_splitter import reparto_invalido

    lineas = ["Cliente: X", "cocina 1 x 1", "baño 1 x 1"]
    assert reparto_invalido(lineas, {"comun": [0], "secciones": [{"lineas": [1]}, {"lineas": [9]}]})       # renglón 9 no existe
    assert reparto_invalido(lineas, {"comun": [0], "secciones": [{"lineas": [1]}, {"lineas": []}]})        # el 2 quedó sin grupo
    assert reparto_invalido(lineas, {"comun": [0], "secciones": [{"lineas": [1, 9]}, {"lineas": [2]}]})    # todo asignado + uno que no existe
    assert reparto_invalido(lineas, ["no", "es", "un", "dict"]) and reparto_invalido(lineas, {"secciones": []})
    assert not reparto_invalido(lineas, {"comun": [0], "secciones": [{"lineas": [1]}, {"lineas": [2]}]})


# ── R5–R7: lo que el modelo manda al CALCULAR (tool_use) y fallas del propio cálculo ──

async def test_r5_tool_use_con_tipos_invalidos_no_guarda_ningun_importe(client, golden, mundo, monkeypatch, db_engine):
    """El modelo manda tomas_qty como texto («dos») en vez de número: el cálculo se rechaza y no queda ningún importe."""
    _raiz, qid, _c = await hasta_el_calculo(client, golden, monkeypatch, "r5")
    eventos = await F.chat(client, qid, "[DUAL_READ_CONFIRMED]{}")
    assert eventos[-1]["type"] == "done"
    await sin_importe(db_engine, qid)
    calc = (await client.get(f"/api/quotes/{qid}/calculation")).json()
    assert calc["status"] != "ok" and not calc.get("lines")
    bd = await F.bd_de(db_engine, qid)
    assert "error" not in bd and "mo_items" not in bd and bd.get("ok") is not False   # el rechazo no se guardó como cálculo
    assert ("Mesada cocina", "largo", 2.6, "texto") in piezas_guardadas(bd)             # y el despiece confirmado sigue ahí
