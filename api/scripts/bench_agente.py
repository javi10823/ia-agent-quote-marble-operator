"""Banco del CHAT del agente con el despiece ya confirmado (lo que recibe `calculate_quote`).

`bench_planos.py` mide solo la lectura del plano. Este mide el turno que viene después: el
operador confirmó el despiece (`[DUAL_READ_CONFIRMED]{}`, igual que el botón de /despiece) y
el agente arma los inputs de `calculate_quote` (piezas, m², material, pileta, anafe,
servicios, localidad). Sirve para comparar variantes del loop (p. ej. el modelo de la vuelta
0) sin tocar producción.

Diseño (el más simple que reproduce producción):
- Base SQLite en memoria por corrida (nunca la de producción: el script fuerza DATABASE_URL a
  sqlite y aborta si no lo es). Catálogos: los JSON de `api/catalog/` (la lectura de la base
  falla en sqlite y cae al archivo, como en los tests).
- Estado congelado por caso en `bench-planos/<caso>/agente/estado.json`: el Quote tal como
  queda en producción después de subir plano + brief y confirmar la card de contexto (sale de
  `--preparar`, que corre esos dos turnos reales una vez). El despiece guardado se corrige con
  las piezas del taller si la lectura no coincide (lo que haría el operador en /despiece).
- Turnos que se miden (los mismos que manda el front, DespieceView.handleConfirm):
  1. `[DUAL_READ_CONFIRMED]{}` con el plano restaurado (como router.py).
  2. Si no hubo `calculate_quote`: "Confirmo las piezas y medidas. Seguí con el Paso 2."
- `calculate_quote` corre de verdad (cálculo local, da los mo_items para puntuar servicios);
  se guardan sus inputs. Las herramientas con efectos afuera (generate_documents, Drive) se
  reemplazan por un error; la red solo deja pasar api.anthropic.com.
- Tokens y USD por vuelta del loop y por modelo (precios de `_costo_usd_vuelta`).

Variantes:
  A = actual (Opus en la vuelta 0 con plano de dibujo).
  P3 = `operator_negation_mode: enforce` (parser de negaciones del operador).
  B = `use_opus_after_despiece: false` (vuelta 0 con ANTHROPIC_MODEL si el despiece está
      confirmado).

Uso (desde api/, con ANTHROPIC_API_KEY y ANTHROPIC_MODEL):
    python scripts/bench_agente.py --preparar c05            # una vez por caso (congela el estado)
    python scripts/bench_agente.py --n 1 --variantes A c05   # probar
    python scripts/bench_agente.py --n 5 c05 c10             # A y B, reporte en resultados/
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# ── Aislamiento ANTES de importar la app: nunca la base ni el Drive de producción ──
_TMP = Path(tempfile.mkdtemp(prefix="bench-agente-"))
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ["OUTPUT_DIR"] = str(_TMP / "output")
os.environ["APP_ENV"] = "test"
for _k, _v in {"GOOGLE_SERVICE_ACCOUNT_FILE": str(_TMP / "no-existe.json"), "GOOGLE_DRIVE_FOLDER_ID": "bench",
               "SERVICE_ACCOUNT_BASE64": "", "SECRET_KEY": "bench-agente-secret-key", "QUOTE_API_KEY": "",
               "GOOGLE_OAUTH_CLIENT_ID": "", "GOOGLE_OAUTH_CLIENT_SECRET": "", "CATALOG_VOLUME_DIR": ""}.items():
    os.environ[_k] = _v

import argparse  # noqa: E402
import asyncio  # noqa: E402
import copy  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import statistics  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import puntuar_planos as pp  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2] / "bench-planos"
TURNO_CONFIRMAR = "[DUAL_READ_CONFIRMED]{}"
CHIPS = "Cliente: Cliente Banco · Ambiente: Cocina"  # sin nombres reales (bench-planos/README.md)
TURNO_PASO2 = "Confirmo las piezas y medidas. Seguí con el Paso 2."
TURNO_SEGUIR = "Sí, confirmo todo. Seguí con el cálculo."
PRECIOS = {"opus": (5.0, 25.0, 0.50, 6.25), "sonnet": (3.0, 15.0, 0.30, 3.75)}
MODELO_O = os.environ.get("BENCH_MODELO_O", "claude-opus-5-5")  # variante O: modelo de la vuelta 0 (agent: opus_vuelta0_model)
# Precios de la página de Anthropic (09/12/2026): los 5.5 leen caché a 0,05x la entrada.
PRECIOS_MODELO = {"opus-5": (4.0, 20.0, 0.20, 5.0), "sonnet-5": (2.0, 10.0, 0.10, 2.5)}
CAMPOS = ("material", "localidad", "colocacion", "pileta_qty", "anafe")
_ZOCALO = re.compile(r"z[oó]calo|alzada|revestim", re.I)
_FALDON = re.compile(r"fald[oó]n|frent[ií]n", re.I)


# ── Funciones puras (testeadas en tests/test_bench_agente.py) ───────────────────────────────

def familia(modelo: str) -> str:
    return "opus" if "opus" in (modelo or "") else "sonnet"


def costo_usd(modelo: str, ent: int, sal: int, cl: int, cw: int) -> float:
    pe, ps, pl, pw = next((v for k, v in PRECIOS_MODELO.items() if k in (modelo or "")), PRECIOS[familia(modelo)])
    return (ent * pe + sal * ps + cl * pl + cw * pw) / 1_000_000


def metricas_de_inputs(inp: dict | None) -> dict:
    """Las mismas métricas que `bench_planos.metricas`, pero de lo que el agente mandó a
    `calculate_quote` (m² y piezas de mesada; zócalo en ml; faldones; mesadas sin ancho)."""
    piezas = (inp or {}).get("pieces") or []
    mesadas, zoc_ml, faldones, blanco = [], 0.0, 0, 0
    for p in piezas:
        desc = str(p.get("description") or "")
        largo, prof, cant = p.get("largo"), p.get("prof"), int(p.get("quantity") or 1)
        if _ZOCALO.search(desc) and not re.search(r"mesada", desc, re.I):
            zoc_ml += (largo or 0) * cant
            continue
        if _FALDON.search(desc) and not re.search(r"mesada", desc, re.I):
            faldones += cant
            continue
        if not largo or not prof:
            blanco += cant
            continue
        mesadas.append({"l": round(float(largo), 3), "a": round(float(prof), 3), "cant": cant})
    m2 = sum(m["l"] * m["a"] * m["cant"] for m in mesadas)
    return {"m2_mesadas": round(m2, 2), "zocalo_ml": round(zoc_ml, 2), "faldones": faldones,
            "tramos_en_blanco": blanco, "piezas_det": mesadas}


def _norm(s) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def pileta_qty(inp: dict) -> int:
    if inp.get("pileta_modelos"):
        return sum(int(m.get("quantity") or 0) for m in inp["pileta_modelos"])
    if inp.get("pileta"):
        return int(inp.get("pileta_qty") or 1)
    return 0


def campos_de_inputs(inp: dict | None) -> dict:
    inp = inp or {}
    return {"material": inp.get("material"), "localidad": inp.get("localidad"),
            "colocacion": bool(inp.get("colocacion")), "pileta_qty": pileta_qty(inp),
            "anafe": bool(inp.get("anafe")) and (inp.get("anafe_qty") is None or int(inp["anafe_qty"]) > 0)}


def puntuar_campos(got: dict, exp: dict) -> dict[str, bool]:
    """Campo por campo contra `esperado.json → inputs_calculo`. Material: el esperado está
    contenido en el material resuelto (sin acentos, mayúsculas ni espacios: «PURA STONE» =
    «Purastone»)."""
    out = {}
    for k, v in exp.items():
        g = got.get(k)
        if k == "material":
            out[k] = bool(g) and _norm(v).replace(" ", "") in _norm(g).replace(" ", "")
        elif k == "localidad":
            out[k] = _norm(g) == _norm(v)
        else:
            out[k] = g == v
    return out


def puntuar(corrida: dict, esperado: dict) -> dict:
    """Puntaje de una corrida del agente: lectura (m², piezas, zócalo, faldón, en blanco) y
    servicios con la misma lógica que el banco de planos, más los campos de calculate_quote."""
    if corrida.get("error") or not corrida.get("inputs"):
        r = pp.corrida_fallida()
        r["campos"] = {k: False for k in esperado.get("inputs_calculo", {})}
        return r
    # Lectura sobre lo que recibió el calculador (después de los guardrails del agente, p. ej.
    # guardrail-A que repone las piezas del Paso 1): es lo que se cobra. `lectura_modelo` puntúa
    # lo que tipeó el modelo en la llamada a la herramienta.
    m = metricas_de_inputs(corrida.get("inputs_calc") or corrida["inputs"])
    r = pp.puntuar_corrida(m, esperado, mo_items=corrida.get("mo_items") or [])
    r["lectura_modelo"] = pp.puntuar_corrida(metricas_de_inputs(corrida["inputs"]), esperado)["lectura"]
    r["piezas_det"] = m["piezas_det"]
    r["metricas"] = m
    got = campos_de_inputs(corrida.get("inputs_calc") or corrida["inputs"])
    if corrida.get("material_resuelto"):  # lo que cobra el cálculo, no lo que tipeó el modelo
        got["material"] = corrida["material_resuelto"]
    r["campos"] = puntuar_campos(got, esperado.get("inputs_calculo", {}))
    return r


def agregar(puntajes: list[dict], corridas: list[dict]) -> dict:
    a = pp.agregar_caso(puntajes)
    campos: dict[str, float] = {}
    for p in puntajes:
        for k, ok in (p.get("campos") or {}).items():
            campos.setdefault(k, 0)
            campos[k] += 1 if ok else 0
    a["campos"] = {k: v / max(1, len(puntajes)) for k, v in campos.items()}
    lm = [p["lectura_modelo"] for p in puntajes if p.get("lectura_modelo") is not None]
    a["lectura_modelo"] = statistics.mean(lm) if lm else None
    vueltas = [c.get("vueltas") or [] for c in corridas]
    usd = [sum(v["usd"] for v in vs) for vs in vueltas]
    a["usd_turno"] = statistics.mean(usd) if usd else None
    # Vuelta 0 de CADA turno (la que hoy va con Opus): es lo que cambia la variante B.
    a["usd_vuelta0"] = statistics.mean(sum(v["usd"] for v in vs if v.get("i", 0) == 0) for vs in vueltas) \
        if vueltas else None
    a["vueltas"] = statistics.mean(len(vs) for vs in vueltas) if vueltas else None
    a["turnos"] = statistics.mean(c.get("turnos") or 0 for c in corridas) if corridas else None
    a["usd_fuera_loop"] = statistics.mean(sum(o.get("usd", 0) for o in c.get("otras") or []) for c in corridas) if corridas else None
    tok = {"ent": 0, "sal": 0, "cl": 0, "cw": 0}
    por_modelo: dict[str, float] = {}
    for vs in vueltas:
        for v in vs:
            for k in tok:
                tok[k] += v[k]
            por_modelo[familia(v["modelo"])] = por_modelo.get(familia(v["modelo"]), 0) + v["usd"]
    n = max(1, len(corridas))
    a["tokens_turno"] = {k: v // n for k, v in tok.items()}
    a["usd_por_modelo"] = {k: v / n for k, v in por_modelo.items()}
    a["modelo_vuelta0"] = sorted({familia(v["modelo"]) for vs in vueltas for v in vs if v.get("i", 0) == 0})
    a["fallas"] = sum(1 for c in corridas if c.get("error") or not c.get("inputs"))
    return a


def comparar(a: dict[str, dict], b: dict[str, dict]) -> list[str]:
    """Regresión de B contra A: el criterio del banco (pp.regresiones, A como base) más
    cualquier campo de calculate_quote que B acierte en menos corridas que A."""
    out = list(pp.regresiones(b, a))
    for caso, cb in b.items():
        ca = a.get(caso) or {}
        for k, vb in (cb.get("campos") or {}).items():
            va = (ca.get("campos") or {}).get(k)
            if va is not None and vb < va - 1e-9:
                out.append(f"{caso}: campo {k} {va*100:.0f} % → {vb*100:.0f} %")
    return out


def reporte_md(res: dict[str, dict[str, dict]], regr: list[str], entorno: dict) -> str:
    def p(x):
        return "—" if x is None else f"{x*100:.1f}"

    L = ["# Banco del agente (despiece confirmado → calculate_quote)", "",
         "Entorno: " + ", ".join(f"{k}={v}" for k, v in entorno.items()), "",
         "| caso | var. | n | fallas | media | mín | lectura | lectura modelo | servicios | estab. | campos ok | modelo v0 | turnos | vueltas | USD corrida | USD vueltas 0 | USD fuera del loop |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for caso in sorted({c for v in res.values() for c in v}):
        for var in sorted(res):
            c = res[var].get(caso)
            if not c:
                continue
            campos = " ".join(f"{k}:{v*100:.0f}" for k, v in (c.get("campos") or {}).items())
            L.append(f"| {caso} | {var} | {c['n']} | {c['fallas']} | {p(c['media'])} | {p(c['min'])} | {p(c.get('lectura'))} | {p(c.get('lectura_modelo'))} | "
                     f"{p(c.get('servicios'))} | {p(c.get('estabilidad'))} | {campos} | {','.join(c['modelo_vuelta0'])} | "
                     f"{(c.get('turnos') or 0):.1f} | {(c.get('vueltas') or 0):.1f} | {(c.get('usd_turno') or 0):.4f} | "
                     f"{(c.get('usd_vuelta0') or 0):.4f} | {(c.get('usd_fuera_loop') or 0):.4f} |")
    L += ["", "Tokens medios por turno (ent / sal / caché leído / caché escrito) y USD por modelo:"]
    for var in sorted(res):
        for caso, c in sorted(res[var].items()):
            t = c["tokens_turno"]
            L.append(f"- {var} {caso}: {t['ent']:,} / {t['sal']:,} / {t['cl']:,} / {t['cw']:,} · "
                     + ", ".join(f"{k} {v:.4f}" for k, v in c["usd_por_modelo"].items()))
    L += ["", "Regresiones de B contra A: " + ("; ".join(regr) if regr else "ninguna")]
    return "\n".join(L) + "\n"


def turnos_del_caso(caso_dir: Path) -> list[str]:
    """Los dos turnos del front (DespieceView) y, si el agente pregunta algo, la respuesta fija
    del operador del caso (`agente/operador.json`, sacada del presupuesto del taller) y un
    «seguí». La secuencia es la misma para todas las variantes; se corta al primer cálculo."""
    f = caso_dir / "agente" / "operador.json"
    resp = json.loads(f.read_text()).get("respuesta") if f.exists() else None
    return [TURNO_CONFIRMAR, TURNO_PASO2, *([resp] if resp else []), TURNO_SEGUIR]


# ── Entorno aislado ─────────────────────────────────────────────────────────────────────────

def _blindar() -> None:
    """Red: solo api.anthropic.com. Drive y documentos: error. Se llama antes de cada corrida."""
    import httpx

    def _ok(url) -> bool:
        return str(getattr(url, "host", "")) in ("api.anthropic.com",)

    orig_async, orig_sync = httpx.AsyncClient.send, httpx.Client.send

    async def send_async(self, request, *a, **kw):
        if not _ok(request.url):
            raise RuntimeError(f"bench_agente: red bloqueada → {request.url.host}")
        return await orig_async(self, request, *a, **kw)

    def send_sync(self, request, *a, **kw):
        if not _ok(request.url):
            raise RuntimeError(f"bench_agente: red bloqueada → {request.url.host}")
        return orig_sync(self, request, *a, **kw)

    httpx.AsyncClient.send, httpx.Client.send = send_async, send_sync
    try:
        import requests

        def _no_requests(*a, **kw):
            raise RuntimeError("bench_agente: requests bloqueado")
        requests.Session.request = _no_requests
    except ImportError:
        pass
    import app.modules.agent.tools.drive_tool as dt

    async def _sin_drive(*a, **kw):
        raise RuntimeError("bench_agente: Drive bloqueado")
    dt.upload_single_file_to_drive = dt.upload_to_drive = dt.delete_drive_file = _sin_drive


async def _db():
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.core.database import Base
    from app.models import gmail_connection, gmail_message, plan_topology_cache, quote, usage, user  # noqa: F401
    from app.modules.observability import models as _m  # noqa: F401
    from app.modules.observability import system_config as _s  # noqa: F401

    assert os.environ["DATABASE_URL"].startswith("sqlite"), "bench_agente solo corre contra sqlite"
    eng = create_async_engine("sqlite+aiosqlite://")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return eng, async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)


_COLUMNAS = ("client_name", "project", "material", "localidad", "colocacion", "pileta", "anafe", "sink_type",
             "pieces", "notes", "is_building", "source_files", "messages", "quote_breakdown")


async def _crear_quote(session, estado: dict) -> str:
    from app.models.quote import Quote, QuoteStatus

    qid = f"bench-{uuid.uuid4()}"
    cols = {k: copy.deepcopy(v) for k, v in estado["quote"].items() if k in _COLUMNAS and hasattr(Quote, k)}
    cols.setdefault("client_name", "")
    cols.setdefault("project", "")
    session.add(Quote(id=qid, status=QuoteStatus.DRAFT, **cols))
    await session.commit()
    return qid


async def _turno(svc, session, qid: str, mensaje: str, plan: bytes, plan_nombre: str) -> list[dict]:
    """Un turno como lo arma router.py: historial del Quote + plano restaurado."""
    from sqlalchemy import select

    from app.models.quote import Quote

    q = (await session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    previos = list(q.messages or [])
    chunks = []
    async for c in svc.stream_chat(quote_id=qid, messages=previos, user_message=mensaje,
                                   plan_bytes=plan, plan_filename=plan_nombre, db=session):
        chunks.append(c)
    await session.commit()  # stream_chat ya persiste el historial
    session.expire_all()
    return chunks


class _Medidor:
    """Registra cada vuelta del loop (modelo + tokens) y cada llamada fuera del loop."""

    def __init__(self):
        self.vueltas: list[dict] = []
        self.otras: list[dict] = []

    def instalar(self, agent_mod) -> None:
        original = agent_mod._costo_usd_vuelta

        def medir(modelo, ent, sal, cl, cw):
            self.vueltas.append({"modelo": modelo, "ent": ent, "sal": sal, "cl": cl, "cw": cw,
                                 "usd": costo_usd(modelo, ent, sal, cl, cw)})
            return original(modelo, ent, sal, cl, cw)
        agent_mod._costo_usd_vuelta = medir

        from anthropic.resources.messages import AsyncMessages
        orig_create = AsyncMessages.create
        medidor = self

        async def create(self_, *a, **kw):
            r = await orig_create(self_, *a, **kw)
            u = getattr(r, "usage", None)
            if u and not kw.get("stream"):
                cl = getattr(u, "cache_read_input_tokens", 0) or 0
                cw = getattr(u, "cache_creation_input_tokens", 0) or 0
                medidor.otras.append({"modelo": kw.get("model"), "ent": u.input_tokens, "sal": u.output_tokens,
                                      "usd": costo_usd(kw.get("model") or "", u.input_tokens, u.output_tokens, cl, cw)})
            return r
        AsyncMessages.create = create


async def correr(caso_dir: Path, variante: str, medidor: _Medidor) -> dict:
    """Una corrida: base nueva, estado congelado, turnos de confirmación, inputs de calculate_quote."""
    import app.modules.agent.agent as agent_mod

    estado = json.loads((caso_dir / "agente" / "estado.json").read_text())
    plan = (caso_dir / estado["plano"]).read_bytes()
    eng, Session = await _db()
    capt: dict = {"inputs": None, "mo_items": None, "llamadas": [], "turnos": 0}
    svc = agent_mod.AgentService()
    original = agent_mod.AgentService._execute_tool

    async def ejecutar(self, name, inputs, *a, **kw):
        capt["llamadas"].append(name)
        if name in ("generate_documents",):
            return {"ok": False, "error": "No disponible en el banco: no generar documentos."}
        if name == "calculate_quote":
            capt["inputs"] = copy.deepcopy(inputs)
            r = await original(self, name, inputs, *a, **kw)
            if isinstance(r, dict) and r.get("ok") is not False:
                capt["mo_items"] = [{"description": m.get("description"), "quantity": m.get("quantity")}
                                    for m in (r.get("mo_items") or [])]
                capt["calc_ok"] = True
                capt["material_resuelto"] = r.get("material_name")
                capt["m2_calculo"] = r.get("material_m2")
            else:
                capt["calc_error"] = str((r or {}).get("error"))[:300]
            return r
        return await original(self, name, inputs, *a, **kw)

    calc_orig = agent_mod.calculate_quote

    def calcular(input_data):  # lo que de verdad recibe el calculador (después de los guardrails)
        capt["inputs_calc"] = copy.deepcopy(input_data)
        return calc_orig(input_data)

    agent_mod.AgentService._execute_tool = ejecutar
    agent_mod.calculate_quote = calcular
    cfg_orig = agent_mod.get_ai_config
    agent_mod.get_ai_config = lambda: {**cfg_orig(), "use_opus_after_despiece": variante != "B",
                                         "operator_negation_mode": "enforce" if "3" in variante else "off",
                                         **({"opus_vuelta0_model": MODELO_O} if "O" in variante else {})}
    n0, o0 = len(medidor.vueltas), len(medidor.otras)
    t0 = time.time()
    out: dict = {}
    try:
        async with Session() as s:
            qid = await _crear_quote(s, estado)
            for msg in turnos_del_caso(caso_dir):
                capt["turnos"] += 1
                desde = len(medidor.vueltas)
                chunks = await _turno(svc, s, qid, msg, plan, estado["plano"])
                for j, v in enumerate(medidor.vueltas[desde:]):  # vuelta j del turno
                    v.update({"turno": capt["turnos"], "i": j})
                capt.setdefault("textos", []).append(
                    "".join(c["content"] for c in chunks if c.get("type") == "text")[-1500:])
                if capt["inputs"] is not None:
                    break
    except Exception as e:  # noqa: BLE001 — una corrida rota vale 0, se informa
        import traceback
        _tb = traceback.extract_tb(e.__traceback__)[-1]
        out["error"] = f"{type(e).__name__}: {e} ({Path(_tb.filename).name}:{_tb.lineno})"[:300]
    finally:
        agent_mod.AgentService._execute_tool = original
        agent_mod.calculate_quote = calc_orig
        agent_mod.get_ai_config = cfg_orig
        await eng.dispose()
    out.update({"variante": variante, "inputs": capt["inputs"], "inputs_calc": capt.get("inputs_calc"),
                "mo_items": capt["mo_items"],
                "calc_error": capt.get("calc_error"),
                "material_resuelto": capt.get("material_resuelto"), "m2_calculo": capt.get("m2_calculo"), "llamadas": capt["llamadas"], "turnos": capt["turnos"],
                "textos": capt.get("textos", []),
                "vueltas": medidor.vueltas[n0:], "otras": medidor.otras[o0:], "segs": round(time.time() - t0, 1)})
    if capt["inputs"] is None and "error" not in out:
        ultimo = (capt.get("textos") or [""])[-1].rstrip()
        # una pregunta abierta es un hueco del guion del operador; lo demás, un corte del agente
        out["error"] = ("el agente no llamó a calculate_quote (pregunta abierta: " + ultimo[-160:].replace("\n", " ") + ")"
                        if ultimo.endswith("?") else "el agente no llamó a calculate_quote (sin calcular)")
    elif capt["inputs"] is not None:
        # servicios que el agente cobró sin que ningún turno del operador los haya dado
        dicho = " ".join(turnos_del_caso(caso_dir)).lower()
        inf = [k for k, pal in (("pulido_ml", "pulid"), ("anafe", "anafe")) if capt["inputs"].get(k) and pal not in dicho]
        if inf:
            out["inferencias"] = inf
    return out


# ── Preparación: congela el estado del Quote antes de confirmar el despiece ─────────────────

async def preparar(caso_dir: Path) -> None:
    """Corre de verdad los dos primeros turnos de producción (plano + brief, confirmar la card
    de contexto) y guarda el Quote. Si la lectura no da las piezas del taller, reemplaza los
    tramos por las del taller (es lo que hace el operador al editar el despiece)."""
    from sqlalchemy import select

    import app.modules.agent.agent as agent_mod
    from app.models.quote import Quote

    caso = json.loads((caso_dir / "caso.json").read_text())
    esperado = json.loads((caso_dir / "esperado.json").read_text())
    plano = "plano.pdf" if (caso_dir / "plano.pdf").exists() else "plano.jpg"
    plan = (caso_dir / plano).read_bytes()
    eng, Session = await _db()
    svc = agent_mod.AgentService()
    async with Session() as s:
        qid = await _crear_quote(s, {"quote": {"messages": [], "source_files": [
            {"filename": plano, "type": "application/pdf" if plano.endswith(".pdf") else "image/jpeg"}]}})
        # Como la pantalla «Nuevo presupuesto» (web/src/lib/api/real.ts): chips + brief.
        brief = f"{CHIPS}\n\n{caso['brief']}"
        for msg in (brief, '[CONTEXT_CONFIRMED]{"answers": []}'):
            chunks = await _turno(svc, s, qid, msg, plan, plano)
            print(f"[preparar] {msg[:40]!r}: " + ", ".join(sorted({c['type'] for c in chunks})))
        q = (await s.execute(select(Quote).where(Quote.id == qid))).scalar_one()
        estado = {"plano": plano, "quote": {k: getattr(q, k) for k in _COLUMNAS if hasattr(q, k)}}
    await eng.dispose()
    bd = estado["quote"].get("quote_breakdown") or {}
    dual = bd.get("dual_read_result")
    if not dual or dual.get("error"):
        sys.exit(f"{caso_dir.name}: no quedó despiece guardado ({(dual or {}).get('error')})")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bench_planos import metricas
    m = metricas(dual)
    nota = "lectura igual al taller"
    # Misma vara que el banco de planos (respeta "vara: dudosa"): si la lectura ya puntúa 100 %,
    # queda como la leyó el sistema; si no, el operador la habría corregido.
    if (pp.puntuar_corrida(m, esperado)["lectura"] or 0) < 0.999:
        nota = f"lectura corregida con las piezas del taller (leído: {m['piezas_det']})"
        corregir_despiece(dual, esperado["piezas"])
    estado["preparado"] = {"fecha": time.strftime("%Y-%m-%d"), "nota": nota,
                           "modelo": os.environ.get("ANTHROPIC_MODEL", "config")}
    destino = caso_dir / "agente" / "estado.json"
    destino.parent.mkdir(exist_ok=True)
    texto = json.dumps(estado, ensure_ascii=False, indent=1, default=str)
    destino.write_text(texto.replace(str(_TMP), "<tmp>"))  # sin rutas de la máquina que preparó
    print(f"[preparar] {caso_dir.name}: {nota} → {destino}")


def corregir_despiece(dual: dict, piezas: list[dict]) -> None:
    """Deja en el despiece una mesada por pieza del taller (sin zócalos: los casos del banco
    que se preparan así no llevan). Conserva la estructura de un tramo leído."""
    sectores = dual.get("sectores") or [{"id": "cocina", "tipo": "cocina", "tramos": []}]
    molde = next((t for s in sectores for t in s.get("tramos") or []), {})
    tramos = []
    for i, p in enumerate(x for x in piezas for _ in range(int(x.get("cant", 1)))):
        t = copy.deepcopy(molde)
        t.update({"id": f"t{i + 1}", "descripcion": f"Mesada {i + 1}",
                  "largo_m": {**(molde.get("largo_m") or {}), "valor": p["l"]},
                  "ancho_m": {**(molde.get("ancho_m") or {}), "valor": p["a"]},
                  "zocalos": [], "frentin": [], "regrueso": []})
        t["m2"] = {**(molde.get("m2") or {}), "valor": round(p["l"] * p["a"], 4)}
        tramos.append(t)
    sectores[0]["tramos"] = tramos
    for s in sectores[1:]:
        s["tramos"] = []
    dual["sectores"] = sectores


# ── Main ────────────────────────────────────────────────────────────────────────────────────

async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("casos", nargs="*")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--variantes", default="A,B")
    ap.add_argument("--preparar", action="store_true")
    ap.add_argument("--etiqueta", default="")
    args = ap.parse_args()
    _blindar()
    import logging

    import app.modules.agent.agent as agent_mod
    logging.getLogger().setLevel(logging.ERROR if not os.environ.get("BENCH_LOG") else logging.INFO)

    todos = sorted(p.name for p in RAIZ.iterdir() if (p / "esperado.json").exists())
    casos = [c for pedido in args.casos for c in todos if c == pedido or c.startswith(pedido)] if args.casos else \
        [c for c in todos if (RAIZ / c / "agente" / "estado.json").exists()]
    if not casos:
        sys.exit("Ningún caso. Prepará uno con --preparar <caso>.")
    if args.preparar:
        for c in casos:
            await preparar(RAIZ / c)
        return
    medidor = _Medidor()
    medidor.instalar(agent_mod)
    variantes = [v.strip() for v in args.variantes.split(",") if v.strip()]
    t0 = time.time()
    filas = []
    # En serie: el medidor de vueltas es global y las corridas comparten el caché de prompt.
    for i in range(args.n):
        for c in casos:
            for v in variantes:
                r = await correr(RAIZ / c, v, medidor)
                r.update({"caso": c, "corrida": i})
                e = json.loads((RAIZ / c / "esperado.json").read_text())
                pt = puntuar(r, e)
                r["puntaje"] = {k: pt.get(k) for k in ("caso", "lectura", "lectura_modelo", "servicios", "campos")}
                filas.append(r)
                usd = sum(x["usd"] for x in r["vueltas"])
                m0 = familia(r["vueltas"][0]["modelo"]) if r["vueltas"] else "—"
                print(f"{c:28s} {v} #{i}  caso={pt['caso'] if pt['caso'] is None else round(pt['caso']*100, 1)} "
                      f"campos={pt.get('campos')} v0={m0} turnos={r['turnos']} vueltas={len(r['vueltas'])} USD={usd:.4f} "
                      f"{r.get('error') or ''}" + (f" ⚠ cobró sin que se lo dijeran: {r['inferencias']}" if r.get("inferencias") else ""), flush=True)
                if r.get("inputs"):
                    print("    calculate_quote:", json.dumps({k: r["inputs"].get(k) for k in
                          ("material", "localidad", "colocacion", "pileta", "pileta_qty", "pileta_modelos", "anafe",
                           "pieces")}, ensure_ascii=False)[:600])
                    print("    resuelto:", r.get("material_resuelto"), r.get("m2_calculo"), "mo_items:", r.get("mo_items"))
                elif os.environ.get("BENCH_LOG") or r.get("error"):
                    for t in r.get("textos") or []:
                        print("    texto:", t[-600:].replace("\n", " | "))
    res: dict[str, dict[str, dict]] = {}
    for v in variantes:
        for c in casos:
            fs = [f for f in filas if f["variante"] == v and f["caso"] == c]
            e = json.loads((RAIZ / c / "esperado.json").read_text())
            pts = [puntuar(f, e) for f in fs]
            res.setdefault(v, {})[c] = agregar(pts, fs)
    regr = [r for k in res if k != "A" and "A" in res for r in comparar(res["A"], res[k])]
    entorno = {"agente": os.environ.get("ANTHROPIC_MODEL", "config"), "n": args.n, "segs": round(time.time() - t0)}
    texto = reporte_md(res, regr, entorno)
    print("\n" + texto)
    out = RAIZ / "resultados"
    out.mkdir(exist_ok=True)
    nombre = time.strftime("%Y%m%d-%H%M%S") + "-agente" + (f"-{args.etiqueta}" if args.etiqueta else "")
    (out / f"{nombre}.md").write_text(texto)
    (out / f"{nombre}.json").write_text(json.dumps({"filas": filas, "resumen": res, "regresiones": regr},
                                                   ensure_ascii=False, indent=1, default=str))
    print(f"Guardado en {out / nombre}.md")


if __name__ == "__main__":
    asyncio.run(main())
