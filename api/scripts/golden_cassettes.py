"""Esqueleto para grabar y aceptar cassettes de tests/golden. NO se ejecuta en CI ni en la suite.

    GOLDEN_RECORD=1 python scripts/golden_cassettes.py --record caso1   # llama al modelo REAL (cuesta plata)
    python scripts/golden_cassettes.py --accept caso1                   # revisa lo grabado y lo promueve

--record exige GOLDEN_RECORD=1 y escribe SOLO tests/golden/casos/<nombre>.pendiente.jsonl: nunca pisa el cassette
vigente. --accept muestra, campo por campo, qué cambia contra el cassette vigente y pide confirmación.
Ninguno de los dos toca tests/golden/esperados/: los esperados se escriben a mano desde el brief y las reglas.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

CASOS = Path(__file__).resolve().parent.parent / "tests" / "golden" / "casos"


def _leer(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def grabar(nombre: str) -> int:
    if os.environ.get("GOLDEN_RECORD") != "1":
        print("--record llama al modelo real y cuesta plata: exige GOLDEN_RECORD=1.", file=sys.stderr)
        return 2
    destino = CASOS / f"{nombre}.pendiente.jsonl"
    # PENDIENTE (no implementado a propósito): correr el flujo del caso con el SDK real, tomar cada pedido que
    # `cassette.instalar` registraría (clave, request normalizado) y su respuesta, anonimizarla y escribirla en `destino`.
    raise NotImplementedError(f"esqueleto: la grabación real todavía no está escrita ({destino.name})")


def aceptar(nombre: str) -> int:
    pendiente, vigente = CASOS / f"{nombre}.pendiente.jsonl", CASOS / f"{nombre}.jsonl"
    nuevas = _leer(pendiente)
    if not nuevas:
        print(f"No hay {pendiente.name} para aceptar.", file=sys.stderr)
        return 2
    viejas = {l["clave"]: l for l in _leer(vigente)}
    for l in nuevas:
        previa = viejas.get(l["clave"])
        if previa is None:
            print(f"+ clave nueva {l['clave'][:12]} ({l.get('operacion')})")
            continue
        for campo in sorted(set(previa) | set(l)):
            if previa.get(campo) != l.get(campo):
                print(f"~ {l['clave'][:12]} campo {campo}:\n    antes: {json.dumps(previa.get(campo), ensure_ascii=False)[:300]}"
                      f"\n    ahora: {json.dumps(l.get(campo), ensure_ascii=False)[:300]}")
    if input("¿Promover lo grabado a cassette vigente? [escribí 'si'] ").strip().lower() != "si":
        print("Cancelado: no se cambió nada.")
        return 1
    vigente.write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in nuevas))
    pendiente.unlink()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--record", metavar="CASO")
    g.add_argument("--accept", metavar="CASO")
    a = ap.parse_args()
    return grabar(a.record) if a.record else aceptar(a.accept)


if __name__ == "__main__":
    sys.exit(main())
