"""Regla decidida por el dueño: el m² se suma EXACTO y se redondea solo el TOTAL (mitad hacia arriba).

El m² por pieza que se muestra puede ir redondeado, pero el total y todo cobro (material, colocación,
merma) salen de la suma exacta. Los números de los presupuestos emitidos (015-034) son los esperados.
"""
import pytest

from app.modules.quote_engine.calculator import calculate_m2


def _p(desc, largo, d2, **kw):
    return {"description": desc, "largo": largo, "prof": d2, **kw}


def test_032_baño_suma_exacta_1_84_y_no_1_85_por_pieza():
    # 1,265 + 0,23 + 0,345 = 1,84 (el taller emitió 1,84)
    total, _ = calculate_m2([_p("Mesada", 2.3, 0.55), _p("Zócalo trasero", 2.3, 0.1), _p("Frentin frente", 2.3, 0.15)])
    assert total == 1.84


def test_021_cocina_suma_exacta_3_0406_da_3_04():
    pz = [_p("Tramo 1 L", 1.53, 0.56), _p("Tramo 2 L", 1.315, 0.6), _p("Mesada recta", 1.885, 0.6),
          _p("Zócalo lateral", 1.53, 0.05), _p("Zócalo trasero", 1.86, 0.05), _p("Zócalo recta", 1.885, 0.05)]
    total, _ = calculate_m2(pz)
    assert total == 3.04


def test_el_total_redondea_mitad_hacia_arriba_no_al_par():
    # 0,5 × 0,25 = 0,125 exacto: mitad hacia arriba = 0,13 (el redondeo bancario de Python daría 0,12)
    assert calculate_m2([_p("Mesada", 0.5, 0.25)])[0] == 0.13
    # 023: (30,84 + 8,635) = 39,475 exacto → 39,48 (lo que emitió el taller)
    pz = [_p("MB1 mesada", 1.31, 0.5, quantity=24), _p("MB1 zócalo", 1.31, 0.14, quantity=24),
          _p("MB2 mesada", 1.26, 0.5, quantity=24), _p("MB2 zócalo", 1.26, 0.14, quantity=24)]
    assert calculate_m2(pz)[0] == 39.48


def test_el_detalle_por_pieza_se_muestra_redondeado_pero_el_total_sale_de_la_suma_exacta():
    total, det = calculate_m2([_p("A", 0.5, 0.25), _p("B", 0.5, 0.25), _p("C", 0.5, 0.25), _p("D", 0.5, 0.25)])
    assert total == 0.5                                   # 4 × 0,125 exacto
    assert [d["m2"] for d in det] == [0.13, 0.13, 0.13, 0.13]  # solo display (0,52 si se sumara)
    assert all(d["m2_exacto"] == 0.125 for d in det)


def test_el_calculo_cobra_con_el_total_exacto_y_el_validador_lo_acepta():
    from app.modules.agent.tools.validation_tool import _check_piece_m2
    from app.modules.quote_engine.calculator import calculate_quote

    r = calculate_quote({
        "client_name": "T", "project": "Baño", "material": "PURASTONE GRIS ZEN", "localidad": "Rosario",
        "plazo": "30 dias", "colocacion": True, "pileta": "empotrada_cliente",
        "pieces": [_p("Mesada", 2.3, 0.55), _p("Zócalo trasero", 2.3, 0.1), _p("Frentin frente", 2.3, 0.15)],
    })
    assert r["ok"] and r["material_m2"] == 1.84
    colocacion = next(m for m in r["mo_items"] if "olocaci" in m["description"])
    assert colocacion["quantity"] == 1.84            # la colocación usa el total exacto, no la suma de lo mostrado
    errores, _ = _check_piece_m2(r)
    assert errores == []                              # el validador compara contra la suma exacta


def test_los_decimales_del_total_salen_de_la_config(monkeypatch):
    from app.core import company_config

    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in company_config.get_config().items()}
    assert cfg["redondeo"]["m2_total_decimales"] == 2
    cfg["redondeo"] = {"m2_total_decimales": 1}
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert calculate_m2([_p("Mesada", 2.3, 0.55)])[0] == 1.3      # 1,265 → 1 decimal
