"""Compara los SERVICIOS (mo_items) de un presupuesto contra el taller.

Uso (desde api/):
    python scripts/comparar_servicios.py <caso> <presupuesto.json>

<presupuesto.json> es la respuesta de GET /api/quotes/{id} (o solo su
quote_breakdown). El caso trae en esperado.json:
    "servicios": [{"servicio": "pegado pileta", "cantidad": 2}, ...]
    "servicios_no_cobrados": ["anafe"]

Se compara TIPO y CANTIDAD, nunca el precio: los precios del taller están
actualizados y los del sistema no (Javi, 03/12). Sale con código 1 si
falta un servicio, sobra uno o difiere la cantidad.
"""
import json
import sys
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2] / "bench-planos"


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def coincide(cant: float, esperada: float) -> bool:
    """Unidades (enteros chicos): exactas. Metros (ml, m²): ±2 %."""
    esperada = float(esperada)
    tol = 0.011 if esperada.is_integer() and esperada <= 20 else max(0.011, 0.02 * esperada)
    return abs(cant - esperada) <= tol


def emparejar(esperado: dict, mo_items: list[dict]):
    """Empareja cada servicio esperado con líneas del sistema. Si el taller cobra un servicio en una
    sola línea y el sistema lo parte (ej. colocación por ambiente), se SUMAN las líneas del sistema.
    Si el taller tiene dos líneas del mismo servicio (por material), se empareja una a una."""
    claves = [_norm(e["servicio"]) for e in esperado.get("servicios", [])]
    usados: set[int] = set()
    res = []
    for exp, clave in zip(esperado.get("servicios", []), claves):
        libres = [i for i, it in enumerate(mo_items) if i not in usados and clave in _norm(it.get("description", ""))]
        if not libres:
            res.append((exp, None, 0.0))
            continue
        idxs = libres if claves.count(clave) == 1 else libres[:1]
        usados.update(idxs)
        res.append((exp, idxs, sum(float(mo_items[i].get("quantity", 0)) for i in idxs)))
    return res, usados


def comparar(esperado: dict, mo_items: list[dict]) -> list[str]:
    problemas: list[str] = []
    emparejados, usados = emparejar(esperado, mo_items)
    for exp, idxs, cant in emparejados:
        if idxs is None:
            problemas.append(f"FALTA {exp['servicio']} (esperado {exp['cantidad']})")
        elif not coincide(cant, exp["cantidad"]):
            problemas.append(f"CANTIDAD {exp['servicio']}: sistema {cant:g}, taller {exp['cantidad']:g}")
    for i, it in enumerate(mo_items):
        if i in usados:
            continue
        desc = it.get("description", "")
        prohibido = any(_norm(n) in _norm(desc) for n in esperado.get("servicios_no_cobrados", []))
        problemas.append(("SOBRA (el taller no lo cobró) " if prohibido else "SOBRA ") + f"{desc} x{it.get('quantity')}")
    return problemas


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    caso = next(RAIZ.glob(sys.argv[1] + "*"), None)
    if caso is None:
        print(f"No hay caso {sys.argv[1]}")
        return 2
    esperado = json.loads((caso / "esperado.json").read_text())
    q = json.loads(Path(sys.argv[2]).read_text())
    mo = (q.get("quote_breakdown") or q).get("mo_items") or []
    problemas = comparar(esperado, mo)
    print(f"{caso.name}: {len(mo)} servicios en el sistema")
    for p in problemas:
        print("  ✗", p)
    if not problemas:
        print("  ✓ servicios iguales al taller (tipo y cantidad)")
    return 1 if problemas else 0


if __name__ == "__main__":
    raise SystemExit(main())
