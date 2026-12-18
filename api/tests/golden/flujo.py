"""Pasos del operador por la API real (los mismos que hace la pantalla), para los casos de tests/golden."""
from __future__ import annotations

from app.modules.quote_engine import context_requirements as cr
from tests.golden.conftest import leer_sse
from tests.pedido_fixtures import releer


def zona_con_flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


async def chat(client, qid: str, mensaje: str) -> list[dict]:
    r = await client.post(f"/api/quotes/{qid}/chat", data={"message": mensaje})
    assert r.status_code == 200, r.text
    return leer_sse(r.text)


async def crear_con_brief(client, brief: str) -> str:
    qid = (await client.post("/api/quotes")).json()["id"]
    await chat(client, qid, brief)
    return qid


async def pedido(client, raiz: str) -> dict:
    r = await client.get(f"/api/quotes/{raiz}/pedido")
    assert r.status_code == 200, r.text
    return r.json()


def letras(ped: dict) -> dict[str, str]:
    """{letra: id} de los presupuestos del pedido."""
    out: dict[str, str] = {}
    for e in ped["ambientes"]:
        for p in e["presupuestos"]:
            out[p["letra"]] = p["id"]
    return out


async def confirmar_paso2(client, raiz: str, ambientes: list[dict], datos: dict | None = None):
    cuerpo = {"ambientes": ambientes, **({"datos": datos} if datos else {})}
    return await client.post(f"/api/quotes/{raiz}/pedido/confirmar", json=cuerpo)


async def confirmar_contexto(client, ids: list[str]) -> None:
    for qid in ids:
        await chat(client, qid, '[CONTEXT_CONFIRMED]{"answers":[]}')


async def calcular(client, ids: list[str]) -> None:
    for qid in ids:
        await chat(client, qid, "[DUAL_READ_CONFIRMED]{}")


async def calculo(client, qid: str) -> dict:
    r = await client.get(f"/api/quotes/{qid}/calculation")
    assert r.status_code == 200, r.text
    return r.json()


def linea(calc: dict, texto: str) -> dict | None:
    """La línea del cálculo cuyo rótulo contiene `texto` (sin distinguir mayúsculas)."""
    return next((x for x in calc["lines"] if texto.lower() in x["label"].lower() and not x.get("deleted")), None)


async def piezas(client, qid: str) -> list[tuple]:
    """(tipo, rótulo, largo_m, prof_o_alto_m) como las ve el Despiece de la pantalla."""
    r = await client.get(f"/api/quotes/{qid}/pieces")
    assert r.status_code == 200, r.text
    return [(p["type"], p["label"], round(p["width_mm"] / 1000, 2), round(p["depth_mm"] / 1000, 2)) for p in r.json()["pieces"]]


async def bd_de(db_engine, qid: str) -> dict:
    return (await releer(db_engine, qid)).quote_breakdown


RESP_PASO2_COCINA = {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}
RESP_PASO2_ISLA = {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}
RESP_PASO2_BANO = {"pileta": "De apoyo", "zocalo": "No lleva"}


async def pedido_caso1(client, monkeypatch, paso2, brief, *, calcular_antes: bool):
    """Del brief a Paso 2 confirmado y contexto confirmado; con `calcular_antes` también calcula. Devuelve (raiz, ids, ped, orden)."""
    zona_con_flete(monkeypatch)
    raiz = await crear_con_brief(client, brief)
    ped = await pedido(client, raiz)
    ids = letras(ped)
    r = await confirmar_paso2(client, raiz, paso2)
    assert r.status_code == 200, r.text
    orden = [p["id"] for p in r.json()["presupuestos"]]
    await confirmar_contexto(client, orden)
    if calcular_antes:
        await calcular(client, orden)
    return raiz, ids, ped, orden
