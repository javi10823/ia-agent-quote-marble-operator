"""Arma el esqueleto de un caso de bench-planos/ a partir de un caso exportado (despiece_final).

Uso (desde api/):
    python scripts/caso_a_banco.py casos.jsonl <id_anon> c14-nombre-corto [--salida ../bench-planos]
    python scripts/caso_a_banco.py casos.zip   <id_anon> c14-nombre-corto

Crea `bench-planos/<caso>/esperado.json` con `piezas[{l, a, cant}]` (metros) y m2_mesadas calculado.
Lo que el esqueleto NO puede saber queda para completar a mano (formato en bench-planos/README.md):
zocalo_ml, tramos_en_blanco, faldones, servicios y el plano (plano.pdf / plano.jpg + etapa1.json).
Con --planos en el export, el plano está en planos/<id>/ dentro del ZIP.
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2] / "bench-planos"


def _val(campo):
    if isinstance(campo, dict):
        campo = campo.get("valor")
    try:
        return None if campo is None else float(campo)
    except (TypeError, ValueError):
        return None


def piezas_de(despiece_final: dict | None) -> list[dict]:
    """[{l, a, cant}] en metros; sin las piezas derivadas (las arma el código)."""
    out = []
    for sector in (despiece_final or {}).get("sectores") or []:
        for t in sector.get("tramos") or []:
            if t.get("_derived"):
                continue
            largo, ancho = _val(t.get("largo_m")), _val(t.get("ancho_m"))
            if largo is None or ancho is None:
                continue
            out.append({"l": round(largo, 3), "a": round(ancho, 3), "cant": int(t.get("quantity") or 1)})
    return out


def esqueleto(caso: dict, nota: str = "") -> dict:
    piezas = piezas_de((caso.get("datos") or {}).get("despiece_final"))
    return {
        "m2_mesadas": round(sum(p["l"] * p["a"] * p["cant"] for p in piezas), 2),
        "tramos_en_blanco": 0,
        "zocalo_ml": None,
        "faldones": 0,
        "nota": nota or "Esqueleto armado desde un caso exportado: completar zócalo, faldones, tramos en blanco y servicios con el presupuesto del taller.",
        "piezas": piezas,
    }


def leer_caso(ruta: Path, id_anon: str) -> dict:
    if ruta.suffix == ".zip":
        with zipfile.ZipFile(ruta) as z:
            lineas = z.read("casos.jsonl").decode("utf-8").splitlines()
    else:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
    for ln in lineas:
        if ln.strip():
            c = json.loads(ln)
            if c.get("id") == id_anon:
                return c
    raise SystemExit(f"No hay un caso con id {id_anon} en {ruta}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("origen", type=Path)
    ap.add_argument("id_anon")
    ap.add_argument("nombre", help="carpeta nueva en bench-planos, ej. c14-cocina-l (sin nombres de cliente)")
    ap.add_argument("--salida", type=Path, default=RAIZ)
    a = ap.parse_args(argv)
    destino = a.salida / a.nombre
    if destino.exists():
        print(f"{destino} ya existe: no se pisa.", file=sys.stderr)
        return 1
    esperado = esqueleto(leer_caso(a.origen, a.id_anon))
    destino.mkdir(parents=True)
    (destino / "esperado.json").write_text(json.dumps(esperado, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Creado {destino / 'esperado.json'} con {len(esperado['piezas'])} piezas. Falta: plano, zócalo, faldones, servicios.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
