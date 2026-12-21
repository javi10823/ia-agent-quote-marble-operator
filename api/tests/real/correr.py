"""Runner con el modelo REAL y tope duro. Se lanza a mano; pytest NO lo recoge.

    python -m tests.real.correr --seco                       # lista casos, costo estimado y estado del mes (sin clave, sin red)
    python -m tests.real.correr --gastar [--casos C1,C5] [--presupuesto 3] [--sin-metamorficas]

La clave sale SOLO de os.environ["ANTHROPIC_API_KEY"] (nunca de api/.env). Cada corrida paga tiene que autorizarla Javi
por escrito. Ver tests/real/README.md. Códigos de salida: 0 todo bien, 1 falla real, 2 incompleto o infra, 3 se negó."""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

from tests.real import guardia as G
from tests.real.casos import CASOS, POR_ID
from tests.real.casos_meta import VARIANTES_COSTO

REPORTES = Path(__file__).parent / "reportes"
USD_METAMORFICAS = 0.25
PASA, FLAKY, FALLA, INCOMPLETO, INFRA = "PASA", "FLAKY", "FALLA REAL", "INCOMPLETO", "INFRA"


def seleccionar(texto: str | None) -> list[list]:
    """Casos pedidos (todos si no hay) agrupados en unidades: un caso `sobre` otro corre en el mismo entorno que su base."""
    ids = [x.strip().upper() for x in texto.split(",") if x.strip()] if texto else [c.id for c in CASOS]
    for i in ids:
        if i not in POR_ID:
            raise G.Rechazo(f"caso desconocido: {i} (hay {', '.join(POR_ID)})")
    ids = set(ids) | {POR_ID[i].sobre for i in ids if POR_ID[i].sobre}
    unidades: list[list] = []
    for c in CASOS:
        if c.id not in ids:
            continue
        if c.sobre:
            next(u for u in unidades if u[0].id == c.sobre).append(c)
        else:
            unidades.append([c])
    return unidades


def mostrar_seco(args, out=print) -> int:
    unidades = seleccionar(args.casos)
    total = 0.0
    out("MODO SECO: no se llama al modelo, no se pide clave, no se toca la red.\n")
    out(f"{'caso':5} {'split':>5} {'parser':>6} {'haiku':>5} {'agente':>6} {'USD':>6}  descripción")
    for u in unidades:
        for c in u:
            a, b, h, ag = c.llamadas
            out(f"{c.id:5} {a:5} {b:6} {h:5} {ag:6} {c.usd:6.2f}  {c.titulo}" + (f"  [{c.nota}]" if c.nota else ""))
            total += c.usd
    if not args.sin_metamorficas:
        out(f"{'META':5} {'':5} {'':6} {'':5} {'':6} {USD_METAMORFICAS:6.2f}  metamórficas ({VARIANTES_COSTO} lecturas, solo lectura)")
        total += USD_METAMORFICAS
    out(f"\nCosto estimado de la corrida: USD {total:.2f}  (con todo reintentado una vez: USD {2 * total:.2f}).")
    out("Estimado, no medido: se confirma recién en la primera corrida paga.")
    out(f"Topes duros: USD {G.TOPE_CORRIDA_MAX:.0f} por corrida, USD {G.TOPE_MES:.0f} por mes en total, "
        f"USD {G.TOPE_CASO_USD:.2f} y {G.MAX_LLAMADAS_CASO} llamadas por caso.")
    try:
        est = G.estado_mes(G.ruta_gasto(), args.presupuesto)
        out(f"Mes {est['mes']}: gastado USD {est['gastado']:.2f}, disponible USD {est['disponible']:.2f}, "
            f"tope efectivo de esta corrida USD {est['tope_efectivo']:.2f}" + ("  -> EL RUNNER SE NEGARÍA (menos de USD 0,50)." if est["se_niega"] else "."))
    except G.Rechazo as e:
        out(f"Estado del mes: {e}")
    out("\nPara correr de verdad hace falta ANTHROPIC_API_KEY en el entorno y --gastar (autorización escrita de Javi).")
    return 0


# ── corrida real ─────────────────────────────────────────────────────────────────────────────────────────────

def _corto(v):
    if isinstance(v, str):
        return v[:80]
    if isinstance(v, (list, tuple)):
        return [_corto(x) for x in v][:20]
    if isinstance(v, dict):
        return {str(k)[:40]: _corto(x) for k, x in list(v.items())[:20]}
    return v


def _dic(c) -> dict:
    return {"id": c.id, "descripcion": c.descripcion[:100], "critico": c.critico, "ok": c.ok,
            "esperado": _corto(c.esperado), "observado": _corto(c.observado)}


async def _intento(g, mp, unidad, intento: int, anotar_red) -> dict:
    """Una pasada de una unidad en una base nueva. Devuelve {id: {chequeos, estado, cruce, corte}}."""
    from tests.golden.entorno import congelar_mundo
    from tests.real import casos as K
    from tests.real import entorno_real as ER

    res = {}
    async with ER.base_y_cliente() as (client, engine):
        pedidos, desconocidos = congelar_mundo(mp)
        ctx = K.Ctx(client, engine, mp, "real")
        for caso in unidad:
            g.iniciar_caso(f"{caso.id}.{intento}")
            chequeos = await K.ejecutar(caso, ctx)
            corte = g.infra or g.agotada or g.caso_cortado
            estado = INFRA if g.infra else INCOMPLETO if (g.agotada or g.caso_cortado) else (
                PASA if not any(c.critico and not c.ok for c in chequeos) else FALLA)
            res[caso.id] = {"chequeos": chequeos, "estado": estado, "corte": corte, "cruce": await ER.gasto_registrado(engine),
                            "sin_congelar": list(desconocidos)}
    return res


async def _meta(g, mp) -> dict:
    from tests.golden.entorno import congelar_mundo
    from tests.real import casos as K
    from tests.real import casos_meta as M
    from tests.real import entorno_real as ER

    async with ER.base_y_cliente() as (client, engine):
        congelar_mundo(mp)
        ctx = K.Ctx(client, engine, mp, "real")
        g.iniciar_caso("META.1")
        try:
            await M.metamorficas(ctx)
        except Exception as e:  # noqa: BLE001
            ctx.chk("META.excepcion", "las metamórficas terminaron", None, type(e).__name__, ok=False)
        estado = INFRA if g.infra else INCOMPLETO if (g.agotada or g.caso_cortado) else (
            PASA if not any(c.critico and not c.ok for c in ctx.chequeos) else FALLA)
        return {"chequeos": ctx.chequeos, "estado": estado, "corte": g.infra or g.agotada or g.caso_cortado}


async def _todo(g, mp, unidades, con_meta: bool, anotar_red) -> dict:
    out: dict = {}
    for unidad in unidades:
        if g.infra or g.agotada:
            for c in unidad:
                out[c.id] = {"estado": INCOMPLETO if not g.infra else INFRA, "intentos": [], "chequeos": [], "corte": g.infra or g.agotada}
            continue
        intentos = [await _intento(g, mp, unidad, 1, anotar_red)]
        malos = any(r["estado"] == FALLA for r in intentos[0].values())
        if malos and not (g.infra or g.agotada):
            intentos.append(await _intento(g, mp, unidad, 2, anotar_red))     # UNA repetición con base nueva
        for c in unidad:
            estados = [i[c.id]["estado"] for i in intentos]
            ultimo = intentos[-1][c.id]
            if len(estados) == 1 or estados[-1] in (INFRA, INCOMPLETO):
                final = estados[-1]
            else:
                final = FLAKY if estados[-1] == PASA else FALLA      # falló y luego pasó = FLAKY; falló dos veces = FALLA REAL
            out[c.id] = {"estado": final, "estados_por_intento": estados, "chequeos": ultimo["chequeos"],
                         "primera_pasada": intentos[0][c.id]["chequeos"], "corte": ultimo["corte"], "cruce": ultimo["cruce"],
                         "sin_congelar": ultimo["sin_congelar"]}
    if con_meta:
        if g.infra or g.agotada:
            out["META"] = {"estado": INFRA if g.infra else INCOMPLETO, "chequeos": [], "corte": g.infra or g.agotada}
        else:
            out["META"] = await _meta(g, mp)
    return out


def armar_reporte(g, res: dict, ahora) -> dict:
    casos = {}
    for cid, r in res.items():
        etiqueta = cid
        t = {"llamadas": 0, "usd": 0.0, "entrada": 0, "salida": 0, "cache_lectura": 0, "cache_escritura": 0, "segundos": 0.0}
        for n in (1, 2):
            for y in [y for y in g.llamadas if y["caso"] == f"{etiqueta}.{n}"]:
                t["llamadas"] += 1
                t["usd"] = round(t["usd"] + y["usd"], 6)
                for k in ("entrada", "salida", "cache_lectura", "cache_escritura"):
                    t[k] += y[k]
                t["segundos"] = round(t["segundos"] + y["segundos"], 1)
        alertas = [_dic(c) for c in r.get("primera_pasada", r["chequeos"]) if c.critico and not c.ok]
        casos[cid] = {"estado": r["estado"], "corte": r.get("corte"), "consumo": t, "estados_por_intento": r.get("estados_por_intento"),
                      "alerta_critica_en_la_primera": alertas, "cruce_token_usage": r.get("cruce"),
                      "chequeos": [_dic(c) for c in r["chequeos"]],
                      "menores_fallidos": [c.id for c in r["chequeos"] if not c.critico and not c.ok]}
    return {"fecha": ahora.isoformat(timespec="seconds"), "resumen_guardia": g.resumen(), "casos": casos}


def a_markdown(rep: dict) -> str:
    g = rep["resumen_guardia"]
    L = [f"# Corrida real {rep['fecha']}", "",
         f"Gastado en la corrida: USD {g['gastado_usd']:.2f} de {g['tope_corrida_usd']:.2f} · mes: USD {g['gastado_mes_usd']:.2f} de {g['tope_mes_usd']:.0f} · llamadas: {g['llamadas']}"]
    if g["agotada"] or g["infra"]:
        L.append(f"**Cobertura incompleta:** {g['agotada'] or g['infra']}")
    L += ["", "| Caso | Estado | USD | Llamadas | Entrada | Salida | Caché lee/escribe | Seg | token_usage (filas/USD) |", "|---|---|---|---|---|---|---|---|---|"]
    for cid, c in rep["casos"].items():
        k, x = c["consumo"], c.get("cruce_token_usage") or {}
        L.append(f"| {cid} | {c['estado']} | {k['usd']:.3f} | {k['llamadas']} | {k['entrada']} | {k['salida']} | "
                 f"{k['cache_lectura']}/{k['cache_escritura']} | {k['segundos']} | {x.get('filas', '-')}/{x.get('usd', '-')} |")
    for cid, c in rep["casos"].items():
        L += ["", f"## {cid}: {c['estado']}" + (f" ({c['corte']})" if c.get("corte") else "")]
        if c["alerta_critica_en_la_primera"]:
            L.append("ALERTA crítica desde la primera pasada: " + ", ".join(a["id"] for a in c["alerta_critica_en_la_primera"]))
        for q in c["chequeos"]:
            if not q["ok"] or not q["critico"]:
                L.append(f"- {'OK' if q['ok'] else 'FALLA'} {'(menor) ' if not q['critico'] else ''}{q['id']}: {q['descripcion']} · esperado {q['esperado']} · observado {q['observado']}")
    return "\n".join(L) + "\n"


def correr_real(args, env=os.environ) -> int:
    clave = G.verificar_permiso(env, args.gastar)
    unidades = seleccionar(args.casos)
    g = G.Guardia.abrir(G.ruta_gasto(), args.presupuesto)
    try:
        from tests.real import entorno_real as ER

        ER.entorno_de_test(clave)
        ER.importar_config_sin_env()
        import pytest

        mp = pytest.MonkeyPatch()
        incidentes: list[str] = []
        try:
            import app.main as main
            from app.core import catalog_dir

            async def _nada(*a, **k):
                return None

            mp.setattr(main, "_cache_keepalive_loop", _nada)          # el ping de caché llamaría al modelo
            mp.setattr(main, "_barrido_casos_inicial", _nada)
            mp.setattr(catalog_dir, "seed_catalogs_to_db", _nada)
            ER.sin_reintentos_del_sdk(mp)
            g.instalar(mp)
            ER.cerrar_red_salvo_anthropic(mp, incidentes.append)
            res = asyncio.run(_todo(g, mp, unidades, not args.sin_metamorficas, incidentes.append))
        finally:
            mp.undo()
        rep = armar_reporte(g, res, dt.datetime.now())
        rep["incidentes_de_red"] = [i[:120] for i in incidentes]
        base = REPORTES / dt.datetime.now().strftime("%Y-%m-%d-%H%M")
        G.escribir_reporte(base.with_suffix(".json"), json.dumps(rep, ensure_ascii=False, indent=1), clave)
        G.escribir_reporte(base.with_suffix(".md"), a_markdown(rep), clave)
        print(a_markdown(rep))
        print(f"Reportes: {base}.md / .json")
        estados = {c["estado"] for c in rep["casos"].values()}
        return 1 if FALLA in estados else 2 if estados & {INCOMPLETO, INFRA} else 0
    finally:
        g.cerrar()


def main(argv=None, env=os.environ) -> int:
    p = argparse.ArgumentParser(prog="python -m tests.real.correr")
    p.add_argument("--gastar", action="store_true", help="autoriza el gasto real (hace falta la clave en el entorno)")
    p.add_argument("--seco", action="store_true", help="solo lista casos, costo estimado y estado del mes")
    p.add_argument("--casos", help="ids separados por coma, p. ej. C1,C5")
    p.add_argument("--presupuesto", type=float, default=G.TOPE_CORRIDA_MAX, help="tope de esta corrida en USD (máximo 3)")
    p.add_argument("--sin-metamorficas", action="store_true")
    args = p.parse_args(argv)
    try:
        if args.seco:
            return mostrar_seco(args)
        return correr_real(args, env)
    except G.Rechazo as e:
        print(f"SE NIEGA: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
