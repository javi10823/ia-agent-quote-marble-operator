"""Importes aprobados: congela catálogo/config/arquitectos/fecha, corre el calculador y compara con ==.

Los esperados salen de aprobados/quote-NNN.json (copiados del presupuesto emitido, api/examples/*.md), NUNCA del
calculador. Una diferencia solo se acepta si está documentada como excepción con su derivación hecha a mano
(`derivacion_expr`, una cuenta con la regla que NO usa el calculador) y el calculador da exactamente aprobado + Δ.
"""
from __future__ import annotations

import copy
import glob
import json
import math
import os
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal

APROBADOS_DIR = os.path.join(os.path.dirname(__file__), "aprobados")

COINCIDE = "COINCIDE"
CON_EXCEPCION = "COINCIDE_CON_EXCEPCION"
DIFIERE = "DIFIERE"

# Catálogos que el calculador puede pedir además de los congelados: se devuelven vacíos (el caso no usa nada
# de ahí) pero quedan registrados. Cualquier OTRO nombre hace fallar el caso: un precio sin congelar no pasa.
CATALOGOS_VACIOS_PERMITIDOS = {"stock", "material-atributos", "architects"}


def cargar_config_congelada() -> dict:
    with open(os.path.join(APROBADOS_DIR, "config-congelada.json"), encoding="utf-8") as f:
        return json.load(f)


def cargar_aprobados() -> list[dict]:
    casos = []
    for ruta in sorted(glob.glob(os.path.join(APROBADOS_DIR, "quote-*.json"))):
        with open(ruta, encoding="utf-8") as f:
            casos.append(json.load(f))
    return casos


def cargar_faltantes() -> dict:
    with open(os.path.join(APROBADOS_DIR, "faltantes.json"), encoding="utf-8") as f:
        return json.load(f)


def _item_precio(item: dict) -> dict:
    d = {k: v for k, v in item.items() if k != "nota"}
    d.setdefault("currency", "ARS")
    d.setdefault("price_includes_vat", False)
    return d


def catalogos_congelados(ref: dict) -> dict[str, list]:
    """Catálogos del caso, armados SOLO con los precios de `precios_congelados`."""
    p = ref["precios_congelados"]
    cats: dict[str, list] = {
        "labor": [_item_precio(i) for i in p.get("mano_de_obra", [])],
        "delivery-zones": [_item_precio(i) for i in p.get("flete", [])],
        "sinks": [_item_precio(i) for i in p.get("piletas", [])],
        "architects": [copy.deepcopy(i) for i in (p.get("arquitecto") or [])],
        "stock": [],
        "material-atributos": [],
    }
    mat = p["material"]
    cats[mat["catalogo"]] = [_item_precio(mat["item"])]
    return cats


@contextmanager
def mundo_congelado(ref: dict, monkeypatch):
    """Catálogo, config y arquitectos fijos. Devuelve la lista de catálogos que el calculador pidió."""
    from app.core import company_config
    from app.modules.agent.tools import catalog_tool

    cats = catalogos_congelados(ref)
    pedidos: list[str] = []
    desconocidos: list[str] = []

    def _fake(name: str):
        pedidos.append(name)
        if name in cats:
            return copy.deepcopy(cats[name])
        if name.startswith("materials-"):
            return []  # familias que el caso no usa: sin precios, no pueden aportar uno
        if name in CATALOGOS_VACIOS_PERMITIDOS:
            return []
        desconocidos.append(name)
        return []

    monkeypatch.setattr(catalog_tool, "_load_catalog", _fake)
    catalog_tool._catalog_cache.clear()
    monkeypatch.setattr(company_config, "_cache", copy.deepcopy(cargar_config_congelada()))
    monkeypatch.setattr(company_config, "_cache_ts", None)
    yield pedidos, desconocidos


# ── cálculo y extracción de lo que el calculador devolvió ────────────────────────────────────────────────────

def correr(ref: dict) -> dict:
    from app.modules.quote_engine.calculator import calculate_quote

    entrada = copy.deepcopy(ref["entrada"])
    return calculate_quote(entrada)


def _norm(s: str) -> str:
    return (s or "").lower()


def _buscar_concepto(calc: dict, c: dict) -> dict | None:
    clave = _norm(c["clave"])
    if c.get("tipo") == "pileta":
        hall = [s for s in (calc.get("sinks") or []) if clave in _norm(s.get("name"))]
        if len(hall) != 1:
            return None
        s = hall[0]
        q, u = s["quantity"], s["unit_price"]
        return {"cantidad": q, "unitario": u, "total": q * u}
    hall = [m for m in (calc.get("mo_items") or []) if clave in _norm(m.get("description"))]
    if len(hall) != 1:
        return None
    m = hall[0]
    return {"cantidad": m["quantity"], "unitario": m["unit_price"], "total": m["total"]}


def valores_calculados(ref: dict, calc: dict) -> dict[tuple[str, str], object]:
    """(concepto, campo) -> valor del calculador. Un concepto aprobado que no aparece queda en None."""
    v: dict[tuple[str, str], object] = {}
    for c in ref["conceptos"]:
        enc = _buscar_concepto(calc, c)
        for campo in ("cantidad", "unitario", "total"):
            v[(c["clave"], campo)] = 0 if enc is None else enc[campo]  # concepto ausente = 0
    m = ref["material"]
    v[("material", "m2")] = calc.get("material_m2")
    v[("material", "unitario")] = calc.get("material_price_unit")
    v[("material", "total")] = calc.get("material_total")
    v[("sobrante", "m2")] = calc.get("sobrante_m2") or 0
    v[("sobrante", "total")] = calc.get("sobrante_total") or 0
    v[("descuento", "monto")] = calc.get("discount_amount") or 0
    v[("total_ars", "total")] = calc.get("total_ars")
    v[("total_usd", "total")] = calc.get("total_usd")
    return v


def valores_aprobados(ref: dict) -> dict[tuple[str, str], object]:
    v: dict[tuple[str, str], object] = {}
    for c in ref["conceptos"]:
        for campo in ("cantidad", "unitario", "total"):
            v[(c["clave"], campo)] = c[campo]
    m = ref["material"]
    v[("material", "m2")] = m["m2"]
    v[("material", "unitario")] = m["unitario"]
    v[("material", "total")] = m["total"]
    sob = m.get("sobrante") or {"m2": 0, "total": 0}
    v[("sobrante", "m2")] = sob["m2"]
    v[("sobrante", "total")] = sob["total"]
    v[("descuento", "monto")] = (m.get("descuento") or {"monto": 0})["monto"]
    v[("total_ars", "total")] = ref["total_ars"]
    v[("total_usd", "total")] = ref["total_usd"]
    return v


# ── derivación a mano de las excepciones ──────────────────────────────────────────────────────────────────────

def _redondeo(x) -> int:
    """round() del negocio para importes: mitad hacia arriba (no el redondeo bancario de Python)."""
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def evaluar_derivacion(expr: str):
    """Cuenta escrita a mano con la regla del negocio. Solo aritmética + floor/ceil/redondeo; sin el calculador."""
    entorno = {"round": round, "floor": math.floor, "ceil": math.ceil, "redondeo": _redondeo, "round2": lambda x: float(
        Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))}
    return eval(expr, {"__builtins__": {}}, entorno)  # noqa: S307 - expresiones propias del repo, sin builtins


def _num_eq(a, b) -> bool:
    if a is None or b is None:
        return a is b
    return abs(float(a) - float(b)) < 1e-9


def clasificar(ref: dict, calc: dict) -> dict:
    """Devuelve {estado, diferencias, explicadas, errores_excepcion}."""
    if not calc.get("ok"):
        return {"estado": DIFIERE, "diferencias": [{"concepto": "calculate_quote", "campo": "ok",
                                                      "esperado": True, "calculado": calc.get("error")}],
                "explicadas": [], "errores_excepcion": []}
    apr = valores_aprobados(ref)
    cal = valores_calculados(ref, calc)
    excs = {(e["concepto"], e["campo"]): e for e in ref.get("excepciones", [])}
    difs, explicadas, errores = [], [], []

    # conceptos que el calculador devolvió y la referencia no tiene
    claves_ref = [_norm(c["clave"]) for c in ref["conceptos"]]
    for m in calc.get("mo_items") or []:
        if not any(k in _norm(m.get("description")) for k in claves_ref):
            difs.append({"concepto": m.get("description"), "campo": "total", "esperado": None,
                         "calculado": m.get("total"), "delta": m.get("total")})

    for key, esperado in apr.items():
        obtenido = cal.get(key)
        if _num_eq(esperado, obtenido):
            if key in excs:
                errores.append(f"excepción {key} declarada pero el calculador YA coincide con lo aprobado")
            continue
        exc = excs.get(key)
        delta = None if (obtenido is None or esperado is None) else obtenido - esperado
        item = {"concepto": key[0], "campo": key[1], "esperado": esperado, "calculado": obtenido, "delta": delta}
        if exc is None:
            difs.append(item)
            continue
        problemas = []
        if not _num_eq(exc["aprobado"], esperado):
            problemas.append("el 'aprobado' de la excepción no es el de la referencia")
        calculado_decl = exc["calculado"]
        if not _num_eq(calculado_decl, obtenido):
            problemas.append(f"el calculador dio {obtenido} y la excepción dice {calculado_decl}")
        if calculado_decl is not None and exc.get("delta") is not None and not _num_eq(
                exc["delta"], calculado_decl - esperado):
            problemas.append("el delta declarado no es calculado - aprobado")
        if not exc.get("causa") or not exc.get("derivacion") or not exc.get("derivacion_expr"):
            problemas.append("falta causa / derivacion / derivacion_expr")
        else:
            a_mano = evaluar_derivacion(exc["derivacion_expr"])
            if not _num_eq(a_mano, calculado_decl):
                problemas.append(f"la derivación a mano da {a_mano}, no {calculado_decl}")
        if problemas:
            item["problemas"] = problemas
            difs.append(item)
        else:
            explicadas.append({**item, "causa": exc["causa"]})
    # excepciones que apuntan a algo que no existe en la referencia
    for key in excs:
        if key not in apr:
            errores.append(f"excepción {key} no corresponde a ningún concepto de la referencia")
    estado = COINCIDE if not difs and not explicadas and not errores else (
        CON_EXCEPCION if not difs and not errores else DIFIERE)
    return {"estado": estado, "diferencias": difs, "explicadas": explicadas, "errores_excepcion": errores}


def suma_de_conceptos(ref: dict) -> tuple[float, float]:
    """(ARS, USD) sumando solo los conceptos de la propia referencia (sin calculador)."""
    ars = sum(c["total"] for c in ref["conceptos"])
    m = ref["material"]
    mat = m["total"] + (m["sobrante"]["total"] if m.get("sobrante") else 0)
    if m["moneda"] == "ARS":
        return ars + mat, 0
    return ars, mat


def linea_reporte(ref: dict, res: dict) -> str:
    n = ref["id"]
    if res["estado"] == COINCIDE:
        return f"{n}: COINCIDE"
    if res["estado"] == CON_EXCEPCION:
        partes = [f'{e["concepto"]}.{e["campo"]} Δ{e["delta"]:+g} ({e["causa"]})' for e in res["explicadas"]]
        return f"{n}: COINCIDE_CON_EXCEPCION — " + "; ".join(partes)
    partes = [f'{d["concepto"]}.{d["campo"]}: esperado {d["esperado"]}, calculado {d["calculado"]}, Δ {d["delta"]}'
              + (f' [{"; ".join(d["problemas"])}]' if d.get("problemas") else "") for d in res["diferencias"]]
    partes += res["errores_excepcion"]
    return f"{n}: DIFIERE — " + "; ".join(partes)


# ── reporte (lo lee conftest.pytest_terminal_summary) ────────────────────────────────────────────────────────
REPORTE: dict[str, str] = {}
