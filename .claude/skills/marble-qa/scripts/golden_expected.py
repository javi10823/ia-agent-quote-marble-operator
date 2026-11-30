"""Cifras esperadas del brief de referencia (golden-brief-complejo.md), calculadas con el calculador del repo.

Uso (desde la carpeta api/ del CHECKOUT que se quiere probar; el intérprete puede ser el venv del repo principal):
    cd api && <ruta al venv>/bin/python ../.claude/skills/marble-qa/scripts/golden_expected.py
Ojo: usa el código del directorio actual, así que correrlo sobre una copia actualizada de main.

Es la fuente de verdad de «qué tiene que salir»: se arma cada presupuesto con las piezas y servicios
del brief (a mano, sin modelo de lenguaje) y se calcula. Después se compara cantidad por cantidad con lo que muestra la app.
"""
import json
import sys
import os

# Valores de relleno: el calculador no usa red ni base, pero Settings exige estas variables.
for _k, _v in {"DATABASE_URL": "sqlite+aiosqlite:///:memory:", "ANTHROPIC_API_KEY": "x",
               "GOOGLE_DRIVE_FOLDER_ID": "x", "SECRET_KEY": "x" * 20}.items():
    os.environ.setdefault(_k, _v)
sys.path.insert(0, os.getcwd())
from app.modules.quote_engine.calculator import calculate_quote  # noqa: E402

COMUN = {"client_name": "Estudio Prueba - Arq. Laura Test", "localidad": "funes", "plazo": "30 días",
         "colocacion": True, "discount_pct": 5, "is_edificio": False}

PRESUPUESTOS = {
    "1 · Silestone Blanco Norte 20mm (cocina)": {
        "project": "Cocina con isla", "material": "Silestone Blanco Norte 20mm",
        "pieces": [
            {"description": "Mesada tramo 1", "largo": 3.20, "prof": 0.62},
            {"description": "Mesada tramo 2", "largo": 2.10, "prof": 0.62},
            {"description": "Zócalo trasero", "largo": 5.30, "alto": 0.07},
            {"description": "Alzada corrida", "largo": 3.20, "prof": 0.60},
            {"description": "Isla", "largo": 2.40, "prof": 1.10},
            {"description": "Faldón isla", "largo": 2.40, "alto": 0.20},
        ],
        "pileta": "empotrada_johnson", "pileta_sku": "LUXOR171", "pileta_qty": 1,
        "anafe": True, "tomas_qty": 2, "regrueso": True, "regrueso_ml": 6.5,
    },
    "2 · Granito Gris Mara (lavadero)": {
        "project": "Lavadero", "material": "Granito Gris Mara",
        "pieces": [
            {"description": "Mesada lavadero", "largo": 1.60, "prof": 0.60},
            {"description": "Zócalo lavadero", "largo": 1.60, "alto": 0.10},
        ],
        "pileta": "empotrada_johnson", "pileta_sku": "O340", "pileta_qty": 1,
    },
    "3 · Purastone Blanco Paloma 20mm (baño suite)": {
        "project": "Baño suite", "material": "Purastone Blanco Paloma 20mm",
        "pieces": [
            {"description": "Mesada baño", "largo": 1.40, "prof": 0.50},
            {"description": "Zócalo baño", "largo": 1.40, "alto": 0.10},
            {"description": "Faldón baño", "largo": 1.40, "alto": 0.15},
        ],
        "pileta": "apoyo", "pileta_qty": 1,
    },
}

FLETE_SOLO_EN_EL_PRIMERO = True  # SUPUESTO a confirmar con Javi (ver golden-brief-complejo.md)

for i, (nombre, datos) in enumerate(PRESUPUESTOS.items()):
    entrada = {**COMUN, **datos}
    if FLETE_SOLO_EN_EL_PRIMERO and i > 0:
        entrada["skip_flete"] = True
    r = calculate_quote(entrada)
    print(f"\n=== {nombre} ===")
    if not r.get("ok"):
        print("ERROR:", r.get("error"))
        continue
    print("material:", r.get("material_name"), "· USD/m²:", r.get("material_price_unit"))
    print("m² material:", r.get("material_m2"), "· descuento %:", r.get("discount_pct"))
    for p in r.get("piece_details", []):
        print(f"  pieza  {p['description']:<24} {p['largo']} x {p['dim2']}  m²={p['m2']} x{p.get('quantity', 1)}")
    for m in r.get("mo_items", []):
        print(f"  MO     {m['description']:<34} cant={m['quantity']}  total={m['total']}")
    for s in r.get("sinks", []):
        print(f"  pileta {s['name']:<30} x{s['quantity']}  unit={s['unit_price']}")
    print("total_ars (MO+flete):", r.get("total_ars"), "· total_usd (material):", r.get("total_usd"))
    if r.get("warnings"):
        print("avisos:", json.dumps(r["warnings"], ensure_ascii=False))
