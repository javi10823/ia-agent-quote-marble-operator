"""Banco de regresión de la lectura de planos sin texto (etapa de armado de piezas).

Corre `propose_pieces` sobre planos reales con la etapa 1 (cotas, m², textos) congelada,
y compara contra lo que un lector correcto debería sacar de cada plano. Sirve para
medir un cambio de prompt o de reglas ANTES de mergearlo: ningún plano debería empeorar.

Los planos son de clientes y NO van al repo: viven en `bench-planos/` (gitignored), una
carpeta por caso con `plano.jpg`, `etapa1.json` y `esperado.json`.

Cómo se llena: cuando un plano sale mal en producción y tenemos el presupuesto real del
taller, se agrega ANTES de arreglarlo: `plano.jpg` (la imagen), `etapa1.json` (cotas,
areas, notas y brief tal como los leyó la etapa 1: salen del dual_read_result del
presupuesto) y `esperado.json` (m2_mesadas, zocalo_ml y tramos_en_blanco del taller).

Uso (desde api/, con ANTHROPIC_API_KEY; el modelo es PLANOS_MODEL, o el de la config):
    python scripts/bench_planos.py --n 2           # 2 corridas por plano
    python scripts/bench_planos.py --n 2 leo       # solo Leo
    PLANOS_MODEL=claude-opus-5-5 python scripts/bench_planos.py --n 2
Costo con Sonnet 5.5: ~7 mil tokens de entrada + ~2 mil de salida por plano y corrida
(unos 3 centavos de dólar).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "bench-planos"
USO = {"input": 0, "output": 0}


def _contar_tokens() -> None:
    """Suma los tokens de cada llamada a la API (para saber cuánto cuesta medir)."""
    from anthropic.resources.messages import AsyncMessages

    original = AsyncMessages.create

    async def create(self, *a, **kw):
        if os.environ.get("BENCH_EFFORT"):  # para probar otro esfuerzo (solo modelos 5.x)
            kw["extra_body"] = {"output_config": {"effort": os.environ["BENCH_EFFORT"]}}
        r = await original(self, *a, **kw)
        u = getattr(r, "usage", None)
        if u:
            USO["input"] += u.input_tokens or 0
            USO["output"] += u.output_tokens or 0
        return r

    AsyncMessages.create = create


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
        "zocalos_en_0": sum(1 for z in zocalos if not z.get("ml")),
        "faldones": sum(len(t.get("frentin") or []) for t in tramos),
        "piezas": [f'{t["descripcion"][:30]}: {(t.get("largo_m") or {}).get("valor")}×{(t.get("ancho_m") or {}).get("valor")}'
                   + "".join(f' | Z {z.get("lado", "")[:18]} {z.get("ml")}' for z in t.get("zocalos") or [])
                   for t in tramos],
    }


async def correr(caso_dir: Path) -> dict:
    from app.modules.quote_engine.scanned_plan_pieces import propose_pieces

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
    return (f'm² {m["m2_mesadas"]:.2f} (esp. {e["m2_mesadas"]:.2f}, {dm2:+.0f}%) | '
            f'zócalo {m["zocalo_ml"]:.2f} ml (esp. {e["zocalo_ml"]:.2f}, {dz:+.2f}) en_0={m["zocalos_en_0"]}{blanco}')


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("casos", nargs="*")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--dir", default=os.environ.get("BENCH_PLANOS_DIR", str(DEFAULT_DIR)))
    ap.add_argument("--etiqueta", default="")
    args = ap.parse_args()
    base = Path(args.dir)
    casos = args.casos or sorted(p.name for p in base.iterdir() if (p / "etapa1.json").exists())
    _contar_tokens()
    t0 = time.time()
    trabajos = [(c, i) for c in casos for i in range(args.n)]
    resultados = await asyncio.gather(*[correr(base / c) for c, _ in trabajos])
    filas = []
    for (caso, i), m in zip(trabajos, resultados):
        e = json.loads((base / caso / "esperado.json").read_text())
        print(f"{caso:8s} #{i}  " + (m.get("error") or _err(m, e)))
        for p in m["piezas"]:
            print("           ", p)
        filas.append({"caso": caso, "corrida": i, **m})
    print(f"\nTokens: {USO['input']:,} entrada + {USO['output']:,} salida  ·  {time.time() - t0:.0f}s")
    res_dir = base / "resultados"
    res_dir.mkdir(exist_ok=True)
    nombre = time.strftime("%Y%m%d-%H%M%S") + (f"-{args.etiqueta}" if args.etiqueta else "")
    (res_dir / f"{nombre}.json").write_text(json.dumps({"tokens": USO, "filas": filas}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
