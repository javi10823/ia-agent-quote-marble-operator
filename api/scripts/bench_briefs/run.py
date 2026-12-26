"""Corre los briefs por el endpoint REAL /api/quotes/{id}/chat (TestClient ASGI + SQLite en memoria).

Uso: python run.py [indices...]   (sin args = los 10)
Salida: out/caseN.json + out/caseN.txt
"""
import os
import sys
import json
import time
import asyncio
import logging
import traceback
from pathlib import Path

API = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENV = os.path.join(API, ".env")

# Solo la clave y el modelo de Anthropic; nada de base real, Google, etc.
for line in Path(ENV).read_text().splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        if k.strip() in ("ANTHROPIC_API_KEY",):
            os.environ[k.strip()] = v.strip().strip('"').strip("'")
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ["APP_ENV"] = "test"
os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"] = "/nonexistent-sa.json"
os.environ["GOOGLE_DRIVE_FOLDER_ID"] = "test-folder-id"
os.environ["SECRET_KEY"] = "test-secret-key-12345"
os.environ["QUOTE_API_KEY"] = ""
os.environ.pop("OPENAI_API_KEY", None)

sys.path.insert(0, API)
os.chdir(API)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s",
                    filename=os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "run.log"))

from sqlalchemy import text, select  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker  # noqa: E402
from httpx import AsyncClient, ASGITransport  # noqa: E402

from app.core.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.quote import Quote  # noqa: E402
from app.modules.quote_engine.context_requirements import contexto_desde_quote, faltantes  # noqa: E402

from tests.bench_briefs.briefs_data import CASES, message  # noqa: E402

OUT = Path(os.path.dirname(os.path.abspath(__file__))) / "out"
OUT.mkdir(exist_ok=True)


def frontend_ctx(q: Quote) -> dict:
    """Réplica de breakdownToContext + fillMissingFromQuote + datosParaConfirmar (web)."""
    bd = q.quote_breakdown or {}
    ver = bd.get("verified_context_analysis")
    pen = bd.get("context_analysis_pending")
    raw = (ver or {}).get("_brief_analysis_raw") or (pen or {}).get("_brief_analysis_raw") or bd.get("_brief_analysis_raw") or {}

    def find(name):
        for a in (ver, pen):
            if not a:
                continue
            for key in ("data_known", "assumptions"):
                for e in a.get(key) or []:
                    if e.get("field") == name:
                        return e
        return None

    def res(name, rawv):
        e = find(name)
        if e and e.get("value"):
            return e["value"]
        if rawv and str(rawv).strip():
            return str(rawv).strip()
        return None

    cliente = res("Cliente", raw.get("client_name"))
    localidad = res("Localidad", raw.get("localidad"))
    material = res("Material", raw.get("material"))
    e = find("Demora")
    plazo = e["value"] if e and e.get("value") else (f"{raw['demora_dias']} días" if isinstance(raw.get("demora_dias"), (int, float)) else raw.get("demora_dias"))
    am = raw.get("anafe_mentioned")
    # Réplica de context-from-breakdown.ts (rama con fixes f5f41072): None = FALTA
    if raw.get("anafe_count") == 0:
        anafe = False
    elif am is True:
        anafe = True
    elif am is False:
        es_cocina = any("cocina" in str(w).lower() for w in (raw.get("work_types") or []))
        anafe = None if es_cocina else False
    else:
        anafe = None
    # fillMissingFromQuote
    if q.client_name and q.client_name.strip():
        cliente = q.client_name.strip()
    if q.localidad and str(q.localidad).strip():
        localidad = str(q.localidad).strip()
    if bd.get("delivery_days"):
        plazo = bd["delivery_days"]
    if q.material and not material:
        material = q.material
    if (bd.get("anafe") is True or q.anafe is True) and not anafe:
        anafe = True
    return {"client_name": cliente, "project": (q.project or bd.get("project") or None), "material": material,
            "localidad": localidad, "plazo": plazo, "anafe": anafe, "tipo_obra": "edificio" if raw.get("es_edificio") else "particular"}


def pieces_of(card: dict | None) -> list[str]:
    out = []
    if not card:
        return ["<SIN CARD>"]
    for s in card.get("sectores") or []:
        for t in s.get("tramos") or []:
            q = t.get("quantity", 1)
            out.append(f"TRAMO {t.get('descripcion')!r}: {t['largo_m']['valor']} x {t['ancho_m']['valor']} = {t['m2']['valor']} m2 (q={q})")
            for z in t.get("zocalos") or []:
                out.append(f"   {z.get('tipo')} {z.get('lado')!r}: {z.get('ml')} x {z.get('alto_m')} = {z.get('m2')} (q={z.get('quantity')})")
            for f in t.get("frentin") or []:
                out.append(f"   frentin {f.get('lado')!r}: {f.get('ml')} x {f.get('alto_m')} = {f.get('m2')} (q={f.get('quantity')})")
            for r in t.get("regrueso") or []:
                out.append(f"   regrueso {r}")
    for om in card.get("otros_materiales") or []:
        out.append(f"OTRO MATERIAL (excluido) {om.get('material')}: {om.get('piezas')}")
    for k in ("otros_presupuestos", "otros_presupuestos_fallidos", "material_principal", "requires_human_review", "flete_en_principal"):
        if card.get(k):
            out.append(f"{k}: {card.get(k)}")
    return out


def ctx_summary(ctx: dict | None) -> list[str]:
    if not ctx:
        return ["<SIN CONTEXT_ANALYSIS>"]
    out = []
    for key in ("data_known", "assumptions"):
        for e in ctx.get(key) or []:
            out.append(f"{key[:5]} {e.get('field')} = {e.get('value')!r} [{e.get('source')}]" + (f" ({e.get('note')})" if e.get("note") else ""))
    for t in ctx.get("tech_detections") or []:
        out.append(f"tech {json.dumps(t, ensure_ascii=False)[:250]}")
    for p in ctx.get("pending_questions") or []:
        out.append(f"PREGUNTA {p.get('id')}: {p.get('label') or p.get('question')} opts={[o.get('value') if isinstance(o, dict) else o for o in (p.get('options') or [])]} default={p.get('default') or p.get('recommended')}")
    raw = ctx.get("_brief_analysis_raw") or {}
    keep = {k: raw.get(k) for k in ("client_name", "project", "material", "localidad", "work_types", "zocalos", "alzada",
                                    "colocacion", "pileta_mentioned", "pileta_type", "pileta_count", "pileta_simple_doble",
                                    "anafe_mentioned", "anafe_count", "frentin", "regrueso", "demora_dias", "descuento",
                                    "architect_discount", "es_edificio", "isla", "patas") if k in raw}
    out.append("raw " + json.dumps(keep, ensure_ascii=False))
    extra = {k: v for k, v in raw.items() if k not in keep}
    out.append("raw_extra " + json.dumps(extra, ensure_ascii=False)[:1500])
    return out


async def run_case(i: int, session_factory) -> dict:
    msg = message(i)
    rec = {"case": i + 1, "message": msg, "events": [], "error": None}
    transport = ASGITransport(app=app)
    from app.core.auth import create_token, COOKIE_NAME
    t0 = time.monotonic()
    async with AsyncClient(transport=transport, base_url="http://test",
                           cookies={COOKIE_NAME: create_token("qa@test.com")}, timeout=600) as ac:
        r = await ac.post("/api/quotes")
        if r.status_code != 200:
            r = await ac.post("/quotes")
        qid = r.json()["id"]
        rec["quote_id"] = qid
        try:
            async with ac.stream("POST", f"/api/quotes/{qid}/chat", data={"message": msg}) as resp:
                rec["status"] = resp.status_code
                async for line in resp.aiter_lines():
                    if line.startswith("data: "):
                        try:
                            ev = json.loads(line[6:])
                        except Exception:
                            ev = {"raw": line}
                        c = ev.get("content")
                        if ev.get("type") in ("context_analysis", "dual_read_result"):
                            c = f"<{len(c or '')} chars>"
                        rec["events"].append({"type": ev.get("type"), "content": c})
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
    rec["elapsed_s"] = round(time.monotonic() - t0, 1)
    async with session_factory() as s:
        quotes = (await s.execute(select(Quote))).scalars().all()
        mine = [q for q in quotes if q.id == qid] + [q for q in quotes if q.parent_quote_id == qid]
        rec["quotes"] = []
        for q in mine:
            bd = q.quote_breakdown or {}
            ctx = bd.get("context_analysis_pending")
            fq = faltantes(contexto_desde_quote(q))
            fe_ctx = frontend_ctx(q)
            ff = faltantes(fe_ctx)
            user_text = None
            for m in q.messages or []:
                if m.get("role") == "user":
                    c = m.get("content")
                    user_text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict))
                    break
            rec["quotes"].append({
                "id": q.id, "principal": q.id == qid,
                "cols": {"client_name": q.client_name, "project": q.project, "material": q.material,
                         "localidad": q.localidad, "anafe": q.anafe, "pileta": getattr(q, "pileta", None),
                         "colocacion": q.colocacion, "quote_kind": getattr(q, "quote_kind", None),
                         "client_phone": getattr(q, "client_phone", None), "client_email": getattr(q, "client_email", None)},
                "brief_section": user_text,
                "pieces": pieces_of(bd.get("dual_read_result")),
                "context": ctx_summary(ctx),
                "faltantes_columnas": [f["code"] for f in fq["faltantes"]],
                "frontend_ctx": fe_ctx,
                "faltantes_frontend": [f["code"] + ":" + f["mensaje"] for f in ff["faltantes"]],
                "por_defecto_frontend": [(d["campo"], d["valor"]) for d in ff["por_defecto"]],
                "bd_keys": sorted(bd.keys()),
                "card_raw": bd.get("dual_read_result"),
                "ctx_raw": ctx,
            })
    return rec


def render(rec: dict) -> str:
    L = [f"=== CASO {rec['case']} · {rec.get('elapsed_s')}s · status={rec.get('status')} ===", "BRIEF:", rec["message"].replace("\r\n", "\n"), ""]
    if rec.get("error"):
        L.append("ERROR: " + rec["error"])
    L.append("EVENTOS:")
    for e in rec["events"]:
        L.append(f"  [{e['type']}] {str(e['content'])[:400]}")
    L.append(f"PRESUPUESTOS CREADOS: {len(rec.get('quotes', []))}")
    for q in rec.get("quotes", []):
        L.append(f"--- {'PRINCIPAL' if q['principal'] else 'HERMANO'} {q['id'][:8]} cols={json.dumps(q['cols'], ensure_ascii=False)}")
        L.append("  brief de la seccion: " + (q["brief_section"] or "").replace("\r", "").replace("\n", " ⏎ ")[:600])
        L += ["  " + p for p in q["pieces"]]
        L += ["  ctx " + c for c in q["context"]]
        L.append(f"  frontend_ctx: {json.dumps(q['frontend_ctx'], ensure_ascii=False)}")
        L.append(f"  FALTAN (columnas): {q['faltantes_columnas']}")
        L.append(f"  FALTAN (lo que ve el form): {q['faltantes_frontend']}  por_defecto={q['por_defecto_frontend']}")
    return "\n".join(L)


async def main(idx: list[int]):
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalogs (name VARCHAR(100) PRIMARY KEY, content JSON NOT NULL, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        await conn.execute(text("CREATE TABLE IF NOT EXISTS catalog_backups (id INTEGER PRIMARY KEY AUTOINCREMENT, catalog_name VARCHAR(100) NOT NULL, content JSON NOT NULL, source_file VARCHAR(500), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, stats JSON)"))
    sf = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with sf() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    import app.core.database as dbm
    dbm.AsyncSessionLocal = sf
    for i in idx:
        try:
            rec = await run_case(i, sf)
        except Exception as e:
            rec = {"case": i + 1, "message": message(i), "events": [], "error": traceback.format_exc()}
        (OUT / f"case{i+1}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1, default=str))
        txt = render(rec)
        (OUT / f"case{i+1}.txt").write_text(txt)
        print(txt, flush=True)
        print(flush=True)


if __name__ == "__main__":
    args = [int(a) - 1 for a in sys.argv[1:]] or list(range(len(CASES)))
    asyncio.run(main(args))
