"""Regla decidida por el dueño (18/12/2026): la colocación se cobra sobre el m² TOTAL, zócalos incluidos.

El presupuesto emitido 021 cobró solo las mesadas (2,78 m²); la regla vigente es el total con zócalos (3,04 m²).
Ese caso queda documentado como excepción en tests/evaluation/aprobados/quote-021.json, no como error.
"""
from app.modules.quote_engine.calculator import calculate_quote


def test_la_colocacion_incluye_los_zocalos_en_el_m2():
    r = calculate_quote({
        "client_name": "Zara", "project": "Cocina", "material": "GRANITO NEGRO BOREAL EXTRA 2ESP",
        "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6},
                   {"description": "Zócalo", "largo": 2.0, "alto": 0.05}],
        "localidad": "Rosario", "colocacion": True, "pileta": "empotrada_cliente", "plazo": "A convenir",
    })
    colocacion = next(m for m in r["mo_items"] if "olocaci" in m["description"])
    assert r["material_m2"] == 1.3                       # 1,2 de mesada + 0,1 de zócalo
    assert colocacion["quantity"] == r["material_m2"]    # no 1,2: el zócalo también se coloca


def test_el_021_emitido_cobro_solo_mesadas_y_esta_documentado_como_excepcion():
    import json, os
    ruta = os.path.join(os.path.dirname(__file__), "evaluation", "aprobados", "quote-021.json")
    ref = json.load(open(ruta, encoding="utf-8"))
    exc = next(e for e in ref["excepciones"] if e["concepto"] == "colocación" and e["campo"] == "cantidad")
    assert exc["aprobado"] == 2.78 and exc["calculado"] == 3.04
    assert "solo las mesadas" in exc["causa"] and "total con zócalos" in exc["causa"]
