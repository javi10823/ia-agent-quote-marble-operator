"""Genera `catalog/material-atributos.json` deduciendo color y textura del NOMBRE de cada material.

Uso (desde api/):  python scripts/generar_atributos_materiales.py
Cada fila queda con origen «inferido del nombre»: es una primera pasada para revisar, no una verdad.
Lo que no se puede deducir (nombres de fantasía) queda en null. Las palabras salen de
`catalog/config.json → material_vocabulario`.
"""
import json
import sys
from pathlib import Path

API = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API))

from app.modules.quote_engine.material_atributos import deducir  # noqa: E402

cfg = json.loads((API / "catalog" / "config.json").read_text(encoding="utf-8"))
vocab = cfg["material_vocabulario"]
filas = []
for f in sorted((API / "catalog").glob("materials-*.json")):
    familia = f.stem.replace("materials-", "").split("-")[0]
    for it in json.loads(f.read_text(encoding="utf-8")):
        nombre = it.get("name") or ""
        fam = {"puraprima": "puraprima"}.get(familia, familia)
        d = deducir(nombre, fam, vocab)
        filas.append({"sku": it.get("sku"), "name": nombre, "familia": fam, "color": d["color"],
                      "textura": d["textura"], "origen": "inferido del nombre"})
(API / "catalog" / "material-atributos.json").write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
sin_color = sum(1 for x in filas if not x["color"])
sin_tex = sum(1 for x in filas if not x["textura"])
print(f"{len(filas)} materiales · sin color: {sin_color} · sin textura: {sin_tex}")
