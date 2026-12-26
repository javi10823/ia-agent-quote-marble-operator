"""Invariantes de «cambiar opciones y recalcular» (`PATCH /options`, que recalcula por código, sin modelo).

Secuencias al azar (random.Random con semilla fija, sin hypothesis) sobre un presupuesto ya calculado:
- ida y vuelta: después de 4 cambios, volver a las opciones de partida recupera totales y mano de obra;
- en cada paso se conservan el ambiente, la localidad y el plazo (datos del pedido que el recálculo no produce);
- dos cambios de opciones DISTINTAS en cualquier orden dan el mismo resultado.
Los esperados salen de comparar el presupuesto consigo mismo (no de la lógica probada)."""
import random

import pytest

from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from tests.calculo_congelado import mundo_congelado  # noqa: F401
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo

SEMILLA = 20261221
INICIAL = {"pileta": "empotrada_cliente", "pileta_qty": 1, "anafe": True, "tomas_qty": 0, "colocacion": True}
CLAVES_PEDIDO = ("ambiente", "localidad", "plazo")


@pytest.fixture(autouse=True)
def _flete(monkeypatch, mundo_congelado):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


def _cambio(rng: random.Random) -> dict:
    """Un cambio de UNA opción (la pileta y su cantidad van juntas: son una sola decisión)."""
    tipo = rng.choice(["pileta", "pileta_qty", "anafe", "tomas", "colocacion"])
    if tipo == "pileta":
        p = rng.choice(["empotrada_cliente", "apoyo"])   # la Johnson pide un modelo (422 falta_modelo_pileta): otra decisión
        return {"pileta": p, "pileta_qty": rng.randint(1, 3)}
    if tipo == "pileta_qty":
        return {"pileta_qty": rng.randint(1, 4)}
    if tipo == "anafe":
        return {"anafe": rng.random() < 0.5}
    if tipo == "tomas":
        return {"tomas_qty": rng.randint(0, 3)}
    return {"colocacion": rng.random() < 0.5}


def _grupo(c: dict) -> str:
    return "pileta" if ("pileta" in c or "pileta_qty" in c) else next(iter(c))


async def _armar(db_session, client, raiz: str):
    q = quote(raiz, "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM",
              [sector("s1", "cocina", "Cocina", [tramo("Mesada cocina", 2.6, 0.6)])], parent=raiz)
    await guardar(db_session, [q])
    r = await client.post(f"/api/quotes/{raiz}/pedido/confirmar", json={"ambientes": [
        {"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "No lleva"}}]})
    assert r.status_code == 200, r.text
    entrada = {"client_name": "Javi test", "project": "Javi test - Rosario", "material": "Silestone Blanco Norte",
               "localidad": "Rosario", "plazo": "30 días", "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}],
               "colocacion": True, "pileta": "empotrada_cliente", "pileta_qty": 1, "anafe": True}
    res = await AgentService()._execute_tool("calculate_quote", entrada, quote_id=raiz, db=db_session)
    assert res["ok"] is True, res.get("error")


async def _estado(db_engine, qid: str) -> dict:
    q = await releer(db_engine, qid)
    bd = q.quote_breakdown
    return {"total_ars": q.total_ars, "total_usd": q.total_usd,
            "mo": sorted((m["description"], m["quantity"], m["unit_price"], m["total"]) for m in bd["mo_items"]),
            "pedido": {k: bd.get(k) for k in CLAVES_PEDIDO}, "localidad_col": q.localidad}


async def _patch(client, qid, cambio):
    r = await client.patch(f"/api/quotes/{qid}/options", json=cambio)
    assert r.status_code == 200, f"{cambio}: {r.status_code} {r.text}"


async def test_ida_y_vuelta_recupera_totales_y_mano_de_obra_y_conserva_el_pedido(client, db_session, db_engine):
    await _armar(db_session, client, "raiz")
    inicial = await _estado(db_engine, "raiz")
    assert inicial["pedido"]["ambiente"] and inicial["pedido"]["localidad"] == "Rosario" and inicial["localidad_col"] == "Rosario"
    rng = random.Random(SEMILLA)
    for secuencia in range(25):
        for _ in range(4):
            await _patch(client, "raiz", _cambio(rng))
            assert (await _estado(db_engine, "raiz"))["pedido"] == inicial["pedido"], f"secuencia {secuencia}: se perdió el pedido"
        await _patch(client, "raiz", INICIAL)                       # la vuelta: las opciones de partida
        vuelta = await _estado(db_engine, "raiz")
        assert vuelta == inicial, f"secuencia {secuencia}: la vuelta no recupera el presupuesto"


async def test_dos_cambios_de_opciones_distintas_dan_lo_mismo_en_cualquier_orden(client, db_session, db_engine):
    await _armar(db_session, client, "raiz")
    await _armar(db_session, client, "r2")
    rng = random.Random(SEMILLA + 2)
    for _ in range(25):
        c1, c2 = _cambio(rng), _cambio(rng)
        while _grupo(c2) == _grupo(c1):
            c2 = _cambio(rng)
        await _patch(client, "raiz", c1)
        await _patch(client, "raiz", c2)
        await _patch(client, "r2", c2)
        await _patch(client, "r2", c1)
        a, b = await _estado(db_engine, "raiz"), await _estado(db_engine, "r2")
        assert a == b, f"{c1} y {c2}: el orden cambió el resultado"
        # el pedido que se arrastra sigue siendo el de cada raíz (el ambiente es el mismo en las dos)
        assert a["pedido"] == b["pedido"]
