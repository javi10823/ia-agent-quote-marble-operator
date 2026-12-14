"""Calibración del vigía: qué rangos de m² sugieren los presupuestos.

Uso (desde api/):
    python scripts/calibrar_vigia.py                 # solo el banco: bench-planos/*/esperado.json
    VIGIA_API_URL=https://... VIGIA_AUTH_TOKEN=... python scripts/calibrar_vigia.py --meses 12

Banco: usa `m2_mesadas` de cada `esperado.json` (el presupuesto real del taller). Ese número es el total del
plano, no viene por ambiente, así que se informa como una sola fila «total del plano»: sirve para ver la
forma de la distribución, no para fijar rangos de un ambiente.

Producción (opcional): si están `VIGIA_API_URL` (raíz del backend, sin /api) y `VIGIA_AUTH_TOKEN` (el valor de
la cookie `auth_token` de una sesión del operador), llama a GET /api/admin/vigia/calibracion. Nunca se guarda
el token ni se escribe nada: solo imprime. Sin datos reales en el repo.
Solo sugiere: no cambia ninguna configuración.
"""
import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API))

from app.modules.analytics.vigia_calibracion import MIN_PRESUPUESTOS, calcular_calibracion  # noqa: E402

BANCO = API.parent / "bench-planos"
TOTAL = "total del plano"


def m2_del_banco(banco: Path = BANCO) -> list[float]:
    out = []
    for f in sorted(banco.glob("*/esperado.json")):
        try:
            m2 = json.loads(f.read_text()).get("m2_mesadas")
        except (OSError, ValueError):
            continue
        if isinstance(m2, (int, float)) and not isinstance(m2, bool) and m2 > 0:
            out.append(float(m2))
    return out


def _fila(f: dict) -> str:
    def n(x):
        return "-" if x is None else f"{x:.2f}".replace(".", ",")
    sug = f["rango_sugerido"]
    act = f["rango_actual"]
    return (f"{f.get('etiqueta', f['ambiente']):<16} n={f['n']:<4} p2={n(f['p2'])} p50={n(f['p50'])} p98={n(f['p98'])} "
            f"max={n(f['maximo'])}  actual={n(act['m2_min']) if act else '-'}–{n(act['m2_max']) if act else '-'}  "
            f"sugerido={'pocos datos' if sug is None else n(sug['m2_min']) + '–' + n(sug['m2_max'])}  "
            f"con aviso hoy={'-' if f['pct_con_aviso_hoy'] is None else str(f['pct_con_aviso_hoy']).replace('.', ',') + ' %'}")


def desde_api(url: str, token: str, meses: int) -> dict:
    req = urllib.request.Request(f"{url.rstrip('/')}/api/admin/vigia/calibracion?meses={meses}",
                                 headers={"Cookie": f"auth_token={token}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--meses", type=int, default=12)
    args = ap.parse_args()

    vals = m2_del_banco()
    print(f"== Banco de planos ({len(vals)} casos con m2_mesadas) ==")
    filas = calcular_calibracion({TOTAL: vals}, {TOTAL: (0.0, 1000.0, 1000.0)}, MIN_PRESUPUESTOS)
    for f in filas:
        f["etiqueta"] = TOTAL
        f["rango_actual"] = None
        f["pct_con_aviso_hoy"] = None
        print(_fila(f))

    url, token = os.environ.get("VIGIA_API_URL"), os.environ.get("VIGIA_AUTH_TOKEN")
    if url and token:
        data = desde_api(url, token, args.meses)
        print(f"\n== Presupuestos buenos de los últimos {data['meses']} meses ({data['presupuestos']}) ==")
        for f in data["ambientes"]:
            print(_fila(f))
        print(f"Meta: {str(data['meta_pct_con_aviso']).replace('.', ',')} % o menos con aviso. Solo sugiere; los rangos se editan en Configuración.")
    else:
        print("\n(Sin VIGIA_API_URL / VIGIA_AUTH_TOKEN: no se consultan los presupuestos de producción.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
