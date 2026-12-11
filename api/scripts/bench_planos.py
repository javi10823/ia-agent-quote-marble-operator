"""Banco de regresión de la lectura de planos, contra presupuestos reales del taller.

Dos tipos de caso, según los archivos de la carpeta:
- Plano SIN texto (foto o escaneo): `plano.jpg` + `etapa1.json`. Corre `propose_pieces`
  (armado de piezas, PLANOS_MODEL) con la etapa 1 (cotas, m², textos) congelada.
- Plano CON texto (PDF de CAD): `plano.pdf` + `caso.json` ({"brief": ...}). Saca las cotas
  de la capa de texto y corre el lector de varios recortes (o el de siempre), como el agente
  con un PDF sin planilla (ANTHROPIC_MODEL).
Los dos llevan `esperado.json` (m2_mesadas, zocalo_ml, tramos_en_blanco y, opcional,
faldones). Sirve para medir un cambio ANTES de mergearlo: ningún plano debería empeorar.

Los casos viven en `bench-planos/` (en el repo, ANONIMIZADOS: ver `bench-planos/README.md`).
Las corridas se guardan en `bench-planos/resultados/` (gitignored).

Cómo se llena: cuando un plano sale mal en producción y tenemos el presupuesto real del
taller, se agrega ANTES de arreglarlo. Para uno sin texto, `etapa1.json` sale del
dual_read_result del presupuesto (cotas_leidas_por_vision, plan_areas_m2, notas_del_plano).

Uso (desde api/, con ANTHROPIC_API_KEY; el modelo es PLANOS_MODEL, o el de la config):
    python scripts/bench_planos.py --n 2           # 2 corridas por plano
    python scripts/bench_planos.py --n 2 c02       # solo el caso c02-cocina-u-cad
    PLANOS_MODEL=claude-opus-5-5 python scripts/bench_planos.py --n 2
Costo con Sonnet 5.5: ~7 mil tokens de entrada + ~2 mil de salida por plano y corrida
(unos 3 centavos de dólar).
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "bench-planos"
USO = {"input": 0, "output": 0}
# Errores de la API (timeout, sobrecarga, 4xx/5xx) de la corrida en curso: una corrida con errores
# de infraestructura no mide la lectura, se reintenta y, si sigue, se descarta del puntaje.
_INFRA: contextvars.ContextVar = contextvars.ContextVar("infra", default=None)


USO.update({"cache_lectura": 0, "cache_escritura": 0})
BATCH: dict = {"on": False, "pend": [], "ultimo": 0.0, "tarea": None}


def _con_cache(kw: dict) -> dict:
    """Marca el último bloque del primer mensaje del usuario (imagen + prompt, idénticos entre las
    N corridas de un caso) para el caché de prompt de Anthropic: las repeticiones pagan una
    fracción de la entrada. No cambia lo que lee el modelo."""
    try:
        msgs = kw.get("messages") or []
        if msgs and isinstance(msgs[0].get("content"), list) and msgs[0]["content"]:
            bloques = [dict(b) for b in msgs[0]["content"]]
            bloques[-1]["cache_control"] = {"type": "ephemeral"}
            kw = {**kw, "messages": [{**msgs[0], "content": bloques}, *msgs[1:]]}
    except Exception:  # noqa: BLE001 — el caché es una optimización, nunca debe romper la corrida
        pass
    return kw


async def _enviar_lote() -> None:
    """Manda lo pendiente como un lote de la Message Batches API (50 % más barato) y resuelve cada
    pedido cuando el lote termina. Los timeouts del código se desactivan en este modo."""
    import anthropic

    from app.core.config import settings

    pend, BATCH["pend"] = BATCH["pend"], []
    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    try:
        lote = await client.beta.messages.batches.create(requests=[
            {"custom_id": f"r{i}", "params": kw} for i, (kw, _) in enumerate(pend)])
        print(f"[lote] {len(pend)} pedidos enviados ({lote.id})", file=sys.stderr)
        while lote.processing_status != "ended":
            await asyncio.sleep(10)
            lote = await client.beta.messages.batches.retrieve(lote.id)
        resp = {}
        async for r in await client.beta.messages.batches.results(lote.id):
            resp[r.custom_id] = r.result
        for i, (_, fut) in enumerate(pend):
            res = resp.get(f"r{i}")
            if res is not None and res.type == "succeeded":
                fut.set_result(res.message)
            else:
                fut.set_exception(RuntimeError(f"lote: {getattr(res, 'type', 'sin resultado')}"))
    except BaseException as e:  # noqa: BLE001
        for _, fut in pend:
            if not fut.done():
                fut.set_exception(e)


async def _pedir_en_lote(kw: dict):
    """Encola el pedido; cuando deja de llegar gente (5 s) se manda el lote."""
    kw = {k: v for k, v in kw.items() if k not in ("timeout", "extra_headers", "stream")}
    fut = asyncio.get_running_loop().create_future()
    BATCH["pend"].append((kw, fut))
    BATCH["ultimo"] = time.time()

    async def vigilar():
        while time.time() - BATCH["ultimo"] < 5:
            await asyncio.sleep(1)
        if BATCH["pend"]:
            await _enviar_lote()

    if BATCH["tarea"] is None or BATCH["tarea"].done():
        BATCH["tarea"] = asyncio.create_task(vigilar())
    return await fut


def _contar_tokens() -> None:
    """Suma los tokens de cada llamada a la API (para saber cuánto cuesta medir)."""
    from anthropic.resources.messages import AsyncMessages

    original = AsyncMessages.create

    async def create(self, *a, **kw):
        if os.environ.get("BENCH_EFFORT"):  # para probar otro esfuerzo (solo modelos 5.x)
            kw["extra_body"] = {"output_config": {"effort": os.environ["BENCH_EFFORT"]}}
        kw = _con_cache(kw)
        try:
            r = await (_pedir_en_lote(kw) if BATCH["on"] else original(self, *a, **kw))
        except BaseException:  # timeout (cancelación de wait_for), 429, 5xx, 400…
            h = _INFRA.get()
            if h is not None:
                h["n"] += 1
            raise
        u = getattr(r, "usage", None)
        if u:
            USO["input"] += u.input_tokens or 0
            USO["output"] += u.output_tokens or 0
            USO["cache_lectura"] += getattr(u, "cache_read_input_tokens", 0) or 0
            USO["cache_escritura"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        return r

    AsyncMessages.create = create


def _por_alto(zocalos: list[dict]) -> dict[str, float]:
    out: dict[str, float] = {}
    for z in zocalos:
        k = f'{z["alto_m"]:.2f}' if z.get("alto_m") else "?"
        out[k] = round(out.get(k, 0) + (z.get("ml") or 0), 2)
    return dict(sorted(out.items()))


def metricas(dual: dict | None) -> dict:
    tramos = [t for s in (dual or {}).get("sectores") or [] for t in s.get("tramos") or []]
    zocalos = [z for t in tramos for z in t.get("zocalos") or [] if z.get("tipo", "zocalo") == "zocalo"]
    m2 = 0.0
    en_blanco = 0
    for t in tramos:
        largo, ancho = (t.get("largo_m") or {}).get("valor"), (t.get("ancho_m") or {}).get("valor")
        if largo and ancho:
            m2 += largo * ancho
        else:
            en_blanco += 1
    return {
        "m2_mesadas": round(m2, 2),
        "tramos": len(tramos),
        "tramos_en_blanco": en_blanco,
        "zocalo_ml": round(sum(z["ml"] for z in zocalos if z.get("ml")), 2),
        "zocalos": len(zocalos),
        # Informativo, sin peso en el puntaje: ml de zócalo por altura (m). Sin alto leído, clave "?".
        "zocalo_ml_por_alto": _por_alto(zocalos),
        "zocalos_en_0": sum(1 for z in zocalos if not z.get("ml")),
        "faldones": sum(len(t.get("frentin") or []) for t in tramos),
        "piezas_det": [{"l": t["largo_m"]["valor"], "a": t["ancho_m"]["valor"], "cant": 1}
                       for t in tramos if (t.get("largo_m") or {}).get("valor") and (t.get("ancho_m") or {}).get("valor")],
        "piezas": [f'{t["descripcion"][:30]}: {(t.get("largo_m") or {}).get("valor")}×{(t.get("ancho_m") or {}).get("valor")}'
                   + "".join(f' | Z {z.get("lado", "")[:18]} {z.get("ml")}' for z in t.get("zocalos") or [])
                   for t in tramos],
    }


def cotas_de_texto(pdf: bytes, dpi: int) -> tuple[bytes, list, list[str]]:
    """Lo mismo que hace el agente con un PDF con texto y sin planilla: página 1 a JPEG,
    las cotas y las leyendas (zócalo, faldón…) de la capa de texto (pdfplumber, determinista)."""
    import io

    import pdfplumber
    from pdf2image import convert_from_bytes

    from app.modules.quote_engine.cotas_extractor import extract_cotas_from_drawing, extract_specs_from_table

    from app.modules.quote_engine.plan_raster import dpi_para_pdf

    dpi = dpi_para_pdf(pdf, dpi)  # igual que el agente: hojas enormes no pasan los 8000 px
    buf = io.BytesIO()
    convert_from_bytes(pdf, dpi=dpi, first_page=1, last_page=1)[0].save(buf, format="JPEG", quality=85)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        page = doc.pages[0]
        cotas = extract_cotas_from_drawing(page, table_x0=float(page.width or 1e9), dpi=dpi)
        notas = extract_specs_from_table(page, table_x0=float(page.width or 1e9))
    return buf.getvalue(), cotas, notas


async def correr_texto(caso_dir: Path) -> dict:
    """Plano con capa de texto, igual que `_run_dual_read` en el agente: primero el armado de
    piezas con las cotas del texto; si no sirve, el lector de varios recortes (o el de siempre)."""
    from app.modules.agent.tools.catalog_tool import get_ai_config
    from app.modules.quote_engine.cotas_extractor import format_cotas_for_prompt
    from app.modules.quote_engine.dual_reader import dual_read_crop
    from app.modules.quote_engine.multi_crop_reader import read_plan_multi_crop
    from app.modules.quote_engine.scanned_plan_pieces import acceptable, propose_pieces

    caso = json.loads((caso_dir / "caso.json").read_text())
    cfg = get_ai_config()
    img, cotas, notas = await asyncio.to_thread(cotas_de_texto, (caso_dir / "plano.pdf").read_bytes(),
                                                cfg.get("plan_rasterization_dpi", 200))
    dual = None
    if cotas:
        dual = await propose_pieces(img, [c.value for c in cotas], [], caso["brief"], notas=notas)
        if not acceptable(dual, []):
            dual = None
    if dual is None and cfg.get("multi_crop_enabled", False):
        dual = await read_plan_multi_crop(img, cotas=cotas, brief_text=caso["brief"])
        if dual.get("error"):
            dual = None
    if dual is None:
        dual = await dual_read_crop(img, crop_label="plano", planilla_m2=None,
                                    dual_enabled=cfg.get("dual_read_enabled", True),
                                    cotas_text=format_cotas_for_prompt(cotas) if cotas else None,
                                    brief_text=caso["brief"])
    out = metricas(None if dual.get("error") else dual)
    if dual.get("error"):
        out["error"] = str(dual["error"])[:200]
    return out


async def correr(caso_dir: Path) -> dict:
    from app.modules.quote_engine.scanned_plan_pieces import propose_pieces

    if (caso_dir / "caso.json").exists():
        return await correr_texto(caso_dir)
    e1 = json.loads((caso_dir / "etapa1.json").read_text())
    debug: dict = {}
    dual = await propose_pieces((caso_dir / "plano.jpg").read_bytes(), e1["cotas"], e1["areas"], e1["brief"],
                                debug=debug, notas=e1["notas"])
    out = metricas(dual)
    if dual is None:
        out["error"] = debug.get("error") or "sin piezas"
    return out


def _err(m: dict, e: dict) -> str:
    dm2 = (m["m2_mesadas"] - e["m2_mesadas"]) / e["m2_mesadas"] * 100 if e["m2_mesadas"] else 0
    dz = m["zocalo_ml"] - e["zocalo_ml"]
    blanco = "" if m["tramos_en_blanco"] == e["tramos_en_blanco"] else f' | en blanco {m["tramos_en_blanco"]} (esp. {e["tramos_en_blanco"]})'
    fald = "" if "faldones" not in e or m["faldones"] == e["faldones"] else f' | faldones {m["faldones"]} (esp. {e["faldones"]})'
    return (f'm² {m["m2_mesadas"]:.2f} (esp. {e["m2_mesadas"]:.2f}, {dm2:+.0f}%) | '
            f'zócalo {m["zocalo_ml"]:.2f} ml (esp. {e["zocalo_ml"]:.2f}, {dz:+.2f}) en_0={m["zocalos_en_0"]}{blanco}{fald}')


async def verificar_modelos() -> None:
    """Aborta si un modelo configurado no existe: medir con un modelo que da 404 mide otro sistema
    (los casos salen 'Both models failed' y parecen un fallo de lectura)."""
    import anthropic

    from app.core.config import settings

    cli = anthropic.AsyncAnthropic()
    for nombre in sorted({os.environ.get("PLANOS_MODEL") or settings.PLANOS_MODEL, settings.ANTHROPIC_MODEL}):
        try:
            await cli.messages.create(model=nombre, max_tokens=1, messages=[{"role": "user", "content": "ok"}])
        except anthropic.NotFoundError:
            sys.exit(f"El modelo {nombre} no existe (404). Fijá ANTHROPIC_MODEL / PLANOS_MODEL a los de producción.")
    print(f"Modelos verificados: {nombre}")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("casos", nargs="*")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--dir", default=os.environ.get("BENCH_PLANOS_DIR", str(DEFAULT_DIR)))
    ap.add_argument("--etiqueta", default="")
    ap.add_argument("--base", default="",
                    help="línea base (casos.json de una corrida anterior): marca regresiones y sale con código 1 si hay")
    ap.add_argument("--puntuar", action="store_true",
                    help="además del detalle, puntaje 0-100 %% por caso y global (reporte .md en resultados/)")
    ap.add_argument("--batch", action="store_true",
                    help="usa la Message Batches API (50 %% más barato; tarda unos minutos y no tiene timeouts)")
    ap.add_argument("--flag", action="append", default=[], metavar="CLAVE=VALOR",
                    help="fuerza una clave de ai_engine en esta corrida (se puede repetir), p. ej. "
                         "--flag taller_rules_mode=enforce; el reporte la anota para comparar A/B")
    ap.add_argument("--inestables", action="store_true",
                    help="solo los casos inestables (c02, c03, c05): el chequeo barato para cambios de despiece")
    args = ap.parse_args()
    if args.base:
        args.puntuar = True  # sin puntaje no hay con qué comparar
    if args.flag:
        from app.modules.agent.tools import catalog_tool as _ct
        _cfg_ai = dict(_ct.get_ai_config())
        for kv in args.flag:
            k, _, v = kv.partition("=")
            try:
                _cfg_ai[k.strip()] = json.loads(v)
            except ValueError:
                _cfg_ai[k.strip()] = v.strip()
        _ct._ai_config_cache = _cfg_ai  # lo ve todo el que llame a get_ai_config()
        print("Flags forzados:", {kv.partition("=")[0].strip(): _cfg_ai[kv.partition("=")[0].strip()] for kv in args.flag})
        args.etiqueta = args.etiqueta or "-".join(kv.replace("=", "-") for kv in args.flag)
    if args.inestables:
        args.casos = args.casos or ["c02", "c03", "c05"]
    base = Path(args.dir)
    todos = sorted(p.name for p in base.iterdir() if (p / "etapa1.json").exists() or (p / "caso.json").exists())
    # Alcanza con el prefijo del caso: `c02` es `c02-cocina-u-cad`.
    casos = [c for pedido in args.casos for c in todos if c == pedido or c.startswith(pedido)] if args.casos else todos
    if args.casos and not casos:
        sys.exit(f"Ningún caso coincide con {args.casos}. Casos: {', '.join(todos)}")
    _contar_tokens()
    t0 = time.time()
    # Primero la corrida 0 de cada caso y después las repeticiones: así el caché de prompt ya está escrito.
    trabajos = [(c, i) for i in range(args.n) for c in casos]
    if args.batch:
        BATCH["on"] = True
        import app.modules.quote_engine.dual_reader as _dr
        import app.modules.quote_engine.multi_crop_reader as _mc
        import app.modules.quote_engine.scanned_plan_pieces as _sp
        _sp.TIMEOUT_SECONDS = _dr.OPUS_TIMEOUT_SECONDS = 86400
        _mc.GLOBAL_TIMEOUT_SECONDS = _mc.REGION_TIMEOUT_SECONDS = 86400
    await verificar_modelos()
    sem = asyncio.Semaphore(len(trabajos) if args.batch else int(os.environ.get("BENCH_CONCURRENCIA", "3")))  # sin esto, los timeouts falsean el puntaje

    async def con_limite(c: str) -> dict:
        async with sem:
            for intento in range(1, 4):
                h = {"n": 0}
                _INFRA.set(h)
                t = time.time()
                r = await correr(base / c)
                r["segs"] = round(time.time() - t, 1)  # latencia de la corrida (sin la espera del semáforo)
                r["intentos"] = intento
                if h["n"] == 0:
                    return r
                await asyncio.sleep(3 * intento)
            r["infra"] = h["n"]  # tras 3 intentos sigue habiendo errores de la API: no mide la lectura
            return r

    resultados = await asyncio.gather(*[con_limite(c) for c, _ in trabajos])
    filas = []
    for (caso, i), m in zip(trabajos, resultados):
        e = json.loads((base / caso / "esperado.json").read_text())
        print(f"{caso:30s} #{i}  " + (m.get("error") or _err(m, e)))
        for p in m["piezas"]:
            print("           ", p)
        filas.append({"caso": caso, "corrida": i, **m})
    print(f"\nTokens: {USO['input']:,} entrada + {USO['output']:,} salida  ·  caché: {USO['cache_lectura']:,} leídos "
          f"+ {USO['cache_escritura']:,} escritos  ·  {time.time() - t0:.0f}s" + ("  ·  lote (50 %)" if args.batch else ""))
    for f in filas:
        f.setdefault("segs", None)
    res_dir = base / "resultados"
    res_dir.mkdir(exist_ok=True)
    nombre = time.strftime("%Y%m%d-%H%M%S") + (f"-{args.etiqueta}" if args.etiqueta else "")
    (res_dir / f"{nombre}.json").write_text(json.dumps({"tokens": USO, "filas": filas}, ensure_ascii=False, indent=1))
    if args.puntuar:
        if escribir_reporte(base, filas, res_dir / f"{nombre}.md", Path(args.base) if args.base else None):
            sys.exit(1)


def escribir_reporte(base: Path, filas: list[dict], destino: Path, linea_base: Path | None = None) -> bool:
    """Puntaje por caso y global. Servicios no se miden acá (hace falta el cálculo): quedan
    'sin medición'. Ver scripts/puntuar_planos.py."""
    import platform

    import pdfplumber

    import puntuar_planos as pp

    por_caso: dict[str, list[dict]] = {}
    descartadas: dict[str, int] = {}
    # Servicios: capturas del cálculo de producción (bench-planos/servicios-sistema/<cNN>.json).
    # Son una foto del sistema al capturar; se refrescan con el runner de punta a punta.
    snaps: dict[str, list[dict]] = {}
    for sf in (base / "servicios-sistema").glob("*.json"):
        snaps[sf.stem] = json.loads(sf.read_text())["mo_items"]
    mo_de = lambda caso: next((v for k, v in snaps.items() if caso.startswith(k + "-") or caso == k), None)  # noqa: E731
    n_serv = sum(1 for c in {f["caso"] for f in filas}
                 if mo_de(c) and json.loads((base / c / "esperado.json").read_text()).get("servicios"))
    peso_serv = pp.peso_servicios(n_serv)
    for f in filas:
        e = json.loads((base / f["caso"] / "esperado.json").read_text())
        if f.get("infra"):  # la API falló 3 veces: no es un error de lectura, no puntúa (se informa aparte)
            descartadas[f["caso"]] = descartadas.get(f["caso"], 0) + 1
            continue
        if f.get("error"):  # una falla cuenta como 0: descartarla inflaba el puntaje
            por_caso.setdefault(f["caso"], []).append(pp.corrida_fallida())
            continue
        por_caso.setdefault(f["caso"], []).append(pp.puntuar_corrida(f, e, mo_items=mo_de(f["caso"]), peso_serv=peso_serv))
    for c, k in descartadas.items():
        por_caso.setdefault(c, [])
    casos = {c: {**pp.agregar_caso(rs), "infra": descartadas.get(c, 0), "cobertura": next((r["cobertura"] for r in rs if not r.get("fallida")), "sin medición")} for c, rs in por_caso.items()}
    g = pp.global_(casos, {c for c in casos if mo_de(c) and casos[c].get("servicios") is not None})
    entorno = {"pdfplumber": pdfplumber.__version__, "python": platform.python_version(),
               "modelo": os.environ.get("PLANOS_MODEL", "config") + "+" + os.environ.get("ANTHROPIC_MODEL", "config"), "n": len(filas) // max(1, len(casos))}
    n_filas = max(1, len(filas))
    if descartadas:
        entorno["corridas_descartadas_por_falla_de_la_API"] = sum(descartadas.values())
    entorno["tokens_por_corrida"] = f"{USO['input'] // n_filas:,} ent + {USO['output'] // n_filas:,} sal"
    segs = [f["segs"] for f in filas if f.get("segs")]
    if segs:
        entorno["latencia_corrida_s"] = f"media {sum(segs) / len(segs):.0f}, máx {max(segs):.0f}"
    regr = pp.regresiones(casos, json.loads(linea_base.read_text())) if linea_base else []
    texto = pp.reporte_md(casos, g, entorno, regr)
    destino.write_text(texto)
    destino.with_suffix(".casos.json").write_text(json.dumps(casos, ensure_ascii=False, indent=1))
    print("\n" + texto)
    return bool(regr)


if __name__ == "__main__":
    asyncio.run(main())
