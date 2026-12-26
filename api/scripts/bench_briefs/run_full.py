"""Flujo completo v2 (casos 1,3,4,8,9,10): como run_full.py pero
- cuenta tokens/costo de TODAS las llamadas a Anthropic y corta si hay error de límite o pasa el tope;
- si /context/confirm da 422, el operador completa lo que el form marca en rojo (desde los chips) y reintenta 1 vez;
- contesta el modelo de pileta Johnson si el agente lo pregunta (máx 3 turnos extra por presupuesto);
- guarda breakdown + /calculation completos en out/v2_caseN_<qid>.json.
Uso: python run_full2.py 1 3 4 8 9 10
"""
import re
import sys
import json
import asyncio
import traceback

import run  # noqa: E402 as R  # configura env y app
import anthropic
from anthropic.resources.messages import AsyncMessages
from anthropic.lib.streaming import AsyncMessageStream
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from httpx import AsyncClient, ASGITransport
from app.core.database import Base, get_db
from app.main import app
from app.models.quote import Quote
from tests.bench_briefs.briefs_data import CASES

# ---------------- costo ----------------
PRICES = {"opus": (5, 25), "sonnet": (3, 15), "haiku": (1, 5)}
COST = {"usd": 0.0, "calls": 0, "limit_hit": False, "by_model": {}}
CAP_USD = 35.0


def _acc(model, usage):
    if usage is None:
        return
    fam = "opus" if "opus" in model else ("haiku" if "haiku" in model else "sonnet")
    pi, po = PRICES[fam]
    inp = usage.input_tokens or 0
    out = usage.output_tokens or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    usd = (inp * pi + out * po + cr * pi * 0.1 + cw * pi * 1.25) / 1e6
    COST["usd"] += usd
    COST["calls"] += 1
    COST["by_model"][model] = COST["by_model"].get(model, 0) + usd


_orig_create = AsyncMessages.create


async def _create(self, *a, **kw):
    if COST["limit_hit"] or COST["usd"] > CAP_USD:
        raise RuntimeError("QA harness: tope de costo o límite alcanzado, no se llama")
    try:
        r = await _orig_create(self, *a, **kw)
    except Exception as e:
        if "usage limit" in str(e).lower():
            COST["limit_hit"] = True
        raise
    if hasattr(r, "usage"):
        _acc(kw.get("model", "?"), r.usage)
    return r


AsyncMessages.create = _create

_orig_final = AsyncMessageStream.get_final_message


async def _final(self):
    try:
        m = await _orig_final(self)
    except Exception as e:
        if "usage limit" in str(e).lower():
            COST["limit_hit"] = True
        raise
    _acc(getattr(m, "model", "sonnet"), getattr(m, "usage", None))
    return m


AsyncMessageStream.get_final_message = _final

# ---------------- operador ----------------
FIX = {9: {"localidad": "Rosario", "material": "Dekton Laurent 12mm"}, 10: {"localidad": "Bermudez"},
       4: {"material": "Silestone Blanco Norte"}}
FORCE = {9: {"localidad": "Rosario"}, 10: {"localidad": "Funes"}}
PILETA = {1: "La pileta es Johnson C37/18 (simple). Seguí con el cálculo.",
          3: "La pileta es Johnson AXA D78 (doble). Seguí con el cálculo."}


def chips(i):
    c = CASES[i][0]
    d = {}
    m = re.search(r"Cliente:\s*([^·]+)", c)
    if m:
        d["client_name"] = m.group(1).strip()
    m = re.search(r"Ambiente:\s*([^·]+)", c)
    if m:
        d["project"] = m.group(1).strip()
    m = re.search(r"Plazo:\s*([^·]+)", c)
    if m:
        d["plazo"] = m.group(1).strip()
    return d


async def chat(ac, qid, msg):
    out = []
    async with ac.stream("POST", f"/api/quotes/{qid}/chat", data={"message": msg}) as resp:
        async for line in resp.aiter_lines():
            if line.startswith("data: "):
                try:
                    ev = json.loads(line[6:])
                except Exception:
                    continue
                if ev.get("type") in ("text", "error", "action"):
                    out.append(f"[{ev['type']}] {ev.get('content')}")
                elif ev.get("type") in ("dual_read_result", "context_analysis"):
                    out.append(f"[{ev['type']}] <card>")
    raw = "\n".join(out)
    if "límite de uso" in raw:
        COST["limit_hit"] = True
    return raw


def plain(t):
    """Une los tokens [text] en texto legible."""
    return "".join(l[7:] for l in t.split("\n") if l.startswith("[text] ")) or t


async def main(idx):
    from sqlalchemy.pool import StaticPool
    engine = create_async_engine("sqlite+aiosqlite://", echo=False, poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalogs (name VARCHAR(100) PRIMARY KEY, content JSON NOT NULL, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
    sf = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with sf() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    import app.core.database as dbm
    dbm.AsyncSessionLocal = sf
    from app.core.auth import create_token, COOKIE_NAME

    for i in idx:
        if COST["limit_hit"]:
            print("!!! LIMITE DE USO: se frena antes del caso", i + 1, flush=True)
            break
        n = i + 1
        c0 = COST["usd"]
        L = [f"##### V2 CASO {n}"]
        rec = await R.run_case(i, sf)
        (R.OUT / f"v2_case{n}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1, default=str))
        (R.OUT / f"v2_case{n}.txt").write_text(R.render(rec))
        L.append(f"Paso 1: {len(rec.get('quotes', []))} presupuestos; error={rec.get('error')}")
        for q in rec.get("quotes", []):
            L.append(f"  {'PRINCIPAL' if q['principal'] else 'HERMANO'} {q['id'][:8]} cols={json.dumps(q['cols'], ensure_ascii=False)}")
            L.append("    seccion: " + (q["brief_section"] or "").replace("\r", "").replace("\n", " ⏎ ")[:400])
            L += ["    " + p for p in q["pieces"]]
            L.append(f"    frontend_ctx={json.dumps(q['frontend_ctx'], ensure_ascii=False)} faltan={q['faltantes_frontend']}")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                               cookies={COOKIE_NAME: create_token("qa@test.com")}, timeout=900) as ac:
            for q in rec.get("quotes", []):
                if COST["limit_hit"]:
                    break
                qid = q["id"]
                fe = {k: v for k, v in q["frontend_ctx"].items() if v is not None}
                for k, v in FIX.get(n, {}).items():
                    if any(k in f for f in q["faltantes_frontend"]):
                        fe[k] = v
                for k, v in FORCE.get(n, {}).items():
                    L.append(f"  operador corrige {k}: {fe.get(k)!r} -> {v!r}")
                    fe[k] = v
                if fe.get("anafe") is None and any(f.startswith("anafe") for f in q["faltantes_frontend"]):
                    L.append("  form pide anafe -> operador contesta No")
                    fe["anafe"] = False
                L.append(f"--- {'PRINCIPAL' if q['principal'] else 'HERMANO'} {qid[:8]} material={q['cols']['material']}")
                try:
                    r = await ac.post(f"/api/quotes/{qid}/context/confirm", json=fe)
                    if r.status_code == 422:
                        falt = [f.get("campo") for f in (r.json().get("detail", {}).get("faltantes") or [])]
                        L.append(f"  /context/confirm 422 faltan={falt} -> el operador completa desde los chips")
                        ch = chips(i)
                        for campo in falt:
                            if campo in ch:
                                fe[campo] = ch[campo]
                            elif campo == "anafe":
                                fe["anafe"] = False
                            elif campo == "material" and q["cols"].get("material"):
                                fe["material"] = q["cols"]["material"]
                            elif campo in FIX.get(n, {}):
                                fe[campo] = FIX[n][campo]
                        r = await ac.post(f"/api/quotes/{qid}/context/confirm", json=fe)
                    L.append(f"  confirm payload: {json.dumps(fe, ensure_ascii=False)}")
                    L.append(f"  /context/confirm -> {r.status_code} {r.text[:250]}")
                    if r.status_code != 200:
                        continue
                    t0 = await chat(ac, qid, '[CONTEXT_CONFIRMED]{"answers": []}')
                    L.append("  CONTEXT_CONFIRMED: " + plain(t0)[:500].replace("\n", " | "))
                    last = await chat(ac, qid, "[DUAL_READ_CONFIRMED]{}")
                    L.append("  DUAL_READ_CONFIRMED: " + plain(last)[-1200:].replace("\n", " | "))
                    for _ in range(3):
                        if COST["limit_hit"]:
                            break
                        c = (await ac.get(f"/api/quotes/{qid}/calculation")).json()
                        if c.get("status") != "pending":
                            break
                        pl = plain(last)
                        if n in PILETA and re.search(r"pileta", pl, re.I) and re.search(r"modelo|cu[aá]l", pl, re.I):
                            msg = PILETA[n]
                        else:
                            msg = "Confirmo las piezas y medidas. Seguí con el Paso 2."
                        last = await chat(ac, qid, msg)
                        L.append(f"  >> {msg}\n  << " + plain(last)[-1500:].replace("\n", " | "))
                    c = (await ac.get(f"/api/quotes/{qid}/calculation")).json()
                    async with sf() as s:
                        qq = (await s.execute(select(Quote).where(Quote.id == qid))).scalar_one()
                        bd = qq.quote_breakdown or {}
                    (R.OUT / f"v2_case{n}_{qid[:8]}.json").write_text(json.dumps({"bd": bd, "calc": c, "cols": {
                        "project": qq.project, "localidad": qq.localidad, "material": qq.material, "anafe": qq.anafe}},
                        ensure_ascii=False, indent=1, default=str))
                    L.append(f"  calc.status={c.get('status')} cols: project={qq.project!r} anafe={qq.anafe} localidad={qq.localidad} material={qq.material} total_ars={qq.total_ars} total_usd={qq.total_usd}")
                    L.append(f"  bd: project={bd.get('project')!r} localidad={bd.get('localidad')!r} anafe={bd.get('anafe')} material_name={bd.get('material_name')} m2={bd.get('material_m2')} price={bd.get('material_price_unit')} {bd.get('material_currency')}")
                    for p in bd.get("sectors") or []:
                        L.append(f"  sector {p.get('label')}: {p.get('pieces')}")
                    for m in bd.get("mo_items") or []:
                        L.append(f"  MO {m.get('description')} x{m.get('quantity')} @ {m.get('unit_price')}")
                    for s_ in bd.get("sinks") or []:
                        L.append(f"  SINK {json.dumps(s_, ensure_ascii=False)[:200]}")
                    L.append(f"  FLETE calc: {json.dumps(c.get('flete'), ensure_ascii=False)[:300]}")
                    for w in bd.get("warnings") or []:
                        L.append(f"  WARN {str(w)[:250]}")
                except Exception:
                    L.append("  EXC " + traceback.format_exc()[-1500:])
        L.append(f"COSTO caso {n}: USD {COST['usd'] - c0:.2f} (acumulado {COST['usd']:.2f}, {COST['calls']} llamadas, limite={COST['limit_hit']})")
        txt = "\n".join(L)
        (R.OUT / f"v2_full{n}.txt").write_text(txt)
        print(txt, flush=True)
    print(f"COSTO TOTAL APROX: USD {COST['usd']:.2f} · por modelo {json.dumps({k: round(v, 2) for k, v in COST['by_model'].items()})}", flush=True)


if __name__ == "__main__":
    asyncio.run(main([int(a) - 1 for a in sys.argv[1:]]))
