"""Correcciones a mano del cálculo (paso 4): eliminar una línea, cambiar su precio o su cantidad.

El código o la IA pueden equivocarse; el operador tiene que poder corregir el resultado. Pero
**el modelo no calcula**: acá los subtotales, el descuento, la MO y el total se recalculan siempre
por código (misma fórmula que `calculate_quote`, vía `compute_mo_totals`) a partir de las líneas
ya editadas.

Cómo se guarda (todo dentro de `quote_breakdown`):
  - Los campos de siempre (`mo_items`, `sinks`, `material_*`, `total_*`) pasan a tener los valores
    EDITADOS. Por eso el PDF, el Excel, el dashboard y el resto leen el resultado corregido sin
    cambios.
  - `calc_edits` = {"base": <valores calculados originales>, "edits": {<línea>: {...}}, "sig": <firma>}.
    Deshacer una edición = sacarla de `edits` y recalcular todo desde `base`.

Regla ante un recálculo (decisión documentada en docs/reglas-de-negocio.md): lo **eliminado sigue
eliminado** (`volver_a_eliminar`, anotado en `lineas_eliminadas`) y los precios y cantidades corregidos
**se pierden** si el cálculo se rehace (cambio de despiece, `calculate_quote`, `patch_quote_mo`).
Se detecta con la firma: si los campos de hoy ya no coinciden con los que dejó la última edición,
alguien recalculó por debajo y las ediciones quedan obsoletas (no se aplican ni se muestran como
vigentes; la pantalla avisa que se perdieron).

Claves de línea: "material", "sobrante", "mo-<n>", "sink-<n>" (n = posición en el cálculo original).
Función pura: sin DB ni LLM.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any

from app.modules.quote_engine.calculator import compute_mo_totals
from app.modules.quote_engine.mo_quitados import renglon

ACTIONS = ("set_price", "set_qty", "delete")

# Campos del breakdown que reescribe una edición (y que entran en la firma).
_SIG_FIELDS = (
    "mo_items", "sinks", "material_m2", "material_price_unit", "material_total_bruto",
    "material_total", "discount_amount", "sobrante_m2", "sobrante_total",
    "mo_discount_amount", "total_mo_ars", "total_ars", "total_usd",
)


# Tope de cantidades y precios (evita totales absurdos / desbordes por un dedo de más).
MAX_VALUE = 1_000_000_000


# Líneas eliminadas, por lo que son y no por su posición: un recálculo las vuelve a sacar.
CLAVE_ELIMINADAS = "lineas_eliminadas"


class InvalidEdit(ValueError):
    """Edición inválida; el mensaje es un código corto para el endpoint."""


def _sig(bd: dict) -> str:
    payload = json.dumps({k: bd.get(k) for k in _SIG_FIELDS}, sort_keys=True, default=str)
    return hashlib.sha1(payload.encode()).hexdigest()[:16]


def is_supported(bd: dict | None) -> bool:
    """Solo presupuestos residenciales ya calculados (edificio / sin cálculo: no)."""
    bd = bd or {}
    if bd.get("is_edificio") or "paso2_calc" in bd:
        return False
    return bool(bd.get("material_name")) and bd.get("total_ars") is not None


def _snapshot(bd: dict) -> dict:
    return {
        "material_m2": bd.get("material_m2") or 0,
        "material_price_unit": bd.get("material_price_unit") or 0,
        "sobrante_m2": bd.get("sobrante_m2") or 0,
        "sobrante_total": bd.get("sobrante_total") or 0,
        "mo_items": copy.deepcopy(bd.get("mo_items") or []),
        "sinks": copy.deepcopy(bd.get("sinks") or []),
    }


def lost_edits(bd: dict | None) -> bool:
    """True si había ediciones guardadas pero un recálculo posterior las dejó obsoletas."""
    ce = (bd or {}).get("calc_edits")
    return bool(ce and (ce.get("perdidas") or (ce.get("edits") and ce.get("sig") != _sig(bd or {}))))


def mark_edits_discarded(old_bd: dict | None, new_bd: dict) -> dict:
    """Conserva en `new_bd` las ediciones que el recálculo descartó, ya marcadas como obsoletas.

    Sin esto el operador cambia una opción, el total vuelve al valor calculado y nadie le avisa
    que sus correcciones se perdieron: con la firma vencida `lost_edits` es True y la pantalla
    muestra el aviso (aunque el recálculo diera justo los mismos valores base)."""
    ce = (old_bd or {}).get("calc_edits")
    if active_edits(old_bd):
        new_bd["calc_edits"] = {**ce, "sig": "descartadas"}
    return new_bd


def active_edits(bd: dict | None) -> dict:
    """Ediciones vigentes ({} si no hay o quedaron obsoletas por un recálculo)."""
    ce = (bd or {}).get("calc_edits")
    if not ce or not ce.get("edits") or ce.get("sig") != _sig(bd or {}):
        return {}
    return ce["edits"]


def _state(bd: dict) -> tuple[dict, dict]:
    """(base, edits) a usar: los vigentes, o una foto nueva del cálculo de hoy."""
    edits = active_edits(bd)
    if edits:
        return bd["calc_edits"]["base"], copy.deepcopy(edits)
    return _snapshot(bd), {}


def _num(v: Any) -> float:
    if isinstance(v, bool) or v is None:
        raise InvalidEdit("valor_invalido")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise InvalidEdit("valor_invalido")
    if not math.isfinite(f) or f < 0 or f > MAX_VALUE:
        raise InvalidEdit("valor_invalido")
    return int(f) if f == int(f) else round(f, 4)


def _is_flete(item: dict) -> bool:
    return (item.get("description") or "").lower().strip().startswith("flete")


def _valid_keys(base: dict) -> set[str]:
    keys = {"material"}
    if base.get("sobrante_m2") and base.get("sobrante_total"):
        keys.add("sobrante")
    keys.update(f"mo-{i}" for i in range(len(base["mo_items"])))
    keys.update(f"sink-{i}" for i in range(len(base["sinks"])))
    return keys


def _effective(base: dict, edits: dict, currency: str, mo_discount_pct: float, discount_pct: float) -> dict:
    """Valores finales a partir de la base + ediciones. Única fuente del recálculo."""
    e = edits.get("material", {})
    mat_deleted = bool(e.get("delete"))
    m2 = 0 if mat_deleted else e.get("qty", base["material_m2"])
    unit = e.get("price", base["material_price_unit"])
    bruto = 0 if mat_deleted else round(m2 * unit)
    disc_amount = round(bruto * discount_pct / 100) if discount_pct else 0
    net = bruto - disc_amount

    es = edits.get("sobrante", {})
    # Sin material no hay sobrante recuperable que cobrar.
    if es.get("delete") or mat_deleted or not base["sobrante_m2"]:
        sob_m2, sob_total = 0, 0
    else:
        sob_m2 = es.get("qty", base["sobrante_m2"])
        # Sin precio propio, el sobrante sigue al precio del material (regla del cálculo).
        sob_unit = es.get("price", unit)
        sob_total = round(sob_m2 * sob_unit)
        if "qty" not in es and "price" not in es and unit == base["material_price_unit"]:
            sob_total = base["sobrante_total"]

    mo: list[dict] = []
    for i, item in enumerate(base["mo_items"]):
        ei = edits.get(f"mo-{i}", {})
        if ei.get("delete"):
            continue
        item = copy.deepcopy(item)
        if "qty" in ei or "price" in ei:
            item["quantity"] = ei.get("qty", item["quantity"])
            item["unit_price"] = ei.get("price", item["unit_price"])
            item["total"] = round(item["unit_price"] * item["quantity"])
            item["base_price"] = None  # el precio ya no sale del catálogo: no inventar la base s/IVA
            item["edited"] = True
        mo.append(item)

    sinks: list[dict] = []
    for i, s in enumerate(base["sinks"]):
        ei = edits.get(f"sink-{i}", {})
        if ei.get("delete"):
            continue
        s = copy.deepcopy(s)
        if "qty" in ei or "price" in ei:
            s["quantity"] = ei.get("qty", s["quantity"])
            s["unit_price"] = ei.get("price", s["unit_price"])
            s["edited"] = True
        sinks.append(s)

    totals = compute_mo_totals(mo, sinks, mo_discount_pct, currency, net, sob_total)
    return {
        "mo_items": mo, "sinks": sinks,
        "material_m2": m2, "material_price_unit": unit,
        "material_total_bruto": bruto, "material_total": net, "discount_amount": disc_amount,
        "sobrante_m2": sob_m2, "sobrante_total": sob_total,
        **totals,
    }


def _write(bd: dict, base: dict, edits: dict) -> dict:
    new_bd = dict(bd)
    eff = _effective(
        base, edits,
        bd.get("material_currency") or "USD",
        bd.get("mo_discount_pct") or 0,
        bd.get("discount_pct") or 0,
    )
    new_bd.update(eff)
    ids = _ids(base)
    eliminadas = [ids[k] for k, e in edits.items() if e.get("delete") and k in ids]
    if eliminadas:
        new_bd[CLAVE_ELIMINADAS] = eliminadas
    else:
        new_bd.pop(CLAVE_ELIMINADAS, None)
    if edits:
        new_bd["calc_edits"] = {"base": base, "edits": edits, "sig": _sig(new_bd)}
    else:
        new_bd.pop("calc_edits", None)
    return new_bd


def _ids(base: dict) -> dict[str, str]:
    """{clave de línea: identidad}. Dos renglones con el mismo nombre se distinguen por el orden."""
    out = {"material": "material", "sobrante": "sobrante"}
    vistos: dict[str, int] = {}
    for prefijo, lista, nombre in (("mo", base["mo_items"], renglon), ("sink", base["sinks"], _nombre_pileta)):
        for i, item in enumerate(lista):
            ident = f"{prefijo}:{nombre(item)}"
            vistos[ident] = vistos.get(ident, 0) + 1
            out[f"{prefijo}-{i}"] = f"{ident}#{vistos[ident]}"
    return out


def _nombre_pileta(sink: dict) -> str:
    return str(sink.get("name") or "").strip().lower()


def renglones_eliminados(bd: dict | None) -> list[str]:
    """Nombres de los renglones de mano de obra eliminados (para saber si el operador pide uno de vuelta)."""
    return [i[3:].rsplit("#", 1)[0] for i in (bd or {}).get(CLAVE_ELIMINADAS) or [] if i.startswith("mo:")]


def volver_a_eliminar(nuevo_bd: dict, viejo_bd: dict | None, elegidas=()) -> dict:
    """Vuelve a eliminar en un cálculo recién hecho lo que el operador había eliminado. Modifica `nuevo_bd`.

    `elegidas` = palabras de lo que el operador acaba de elegir de nuevo («anafe», «pileta»): eso vuelve a
    cobrarse, igual que el material si ahora es otro. Lo que este cálculo ya no trae se olvida: si se vuelve a
    pedir, se cobra. Los precios y cantidades corregidos no se trasladan, y queda el aviso."""
    viejo = viejo_bd or {}
    ids = [i for i in viejo.get(CLAVE_ELIMINADAS) or []
           if not any(p in i or (p == "pileta" and i.startswith("sink:")) for p in elegidas)]
    antes, ahora = viejo.get("material_name"), nuevo_bd.get("material_name")
    if antes and ahora and antes != ahora:
        ids = [i for i in ids if i not in ("material", "sobrante")]
    perdidas = any("qty" in e or "price" in e for e in active_edits(viejo).values())
    if ids:
        nuevo_bd[CLAVE_ELIMINADAS] = ids
    else:
        nuevo_bd.pop(CLAVE_ELIMINADAS, None)
    if not ids or not is_supported(nuevo_bd):
        if perdidas:  # había precios o cantidades corregidos: se avisa aunque no quede nada eliminado
            nuevo_bd["calc_edits"] = {"perdidas": True}
        return nuevo_bd
    base = _snapshot(nuevo_bd)
    validas = _valid_keys(base)
    edits = {k: {"delete": True} for k, ident in _ids(base).items() if ident in ids and k in validas}
    nuevo_bd.pop(CLAVE_ELIMINADAS, None)
    if edits:
        nuevo_bd.update(_write(nuevo_bd, base, edits))
    if perdidas:
        nuevo_bd.setdefault("calc_edits", {})["perdidas"] = True
    return nuevo_bd


def apply_edit(bd: dict, key: str, action: str, value: Any = None) -> dict:
    """Devuelve un breakdown nuevo con la edición aplicada y todo recalculado por código."""
    if action not in ACTIONS:
        raise InvalidEdit("accion_invalida")
    if not is_supported(bd):
        raise InvalidEdit("calculo_no_editable")
    base, edits = _state(bd)
    if key not in _valid_keys(base):
        raise InvalidEdit("linea_no_encontrada")
    cur = dict(edits.get(key, {}))
    if action == "delete":
        cur = {"delete": True}
    else:
        v = _num(value)
        if action == "set_qty":
            cur["qty"] = v
        else:
            cur["price"] = v
        cur.pop("delete", None)
    edits[key] = cur
    return _write(bd, base, edits)


def restore_line(bd: dict, key: str | None = None) -> dict:
    """Deshace la edición de una línea (o todas si key es None) y vuelve al valor calculado."""
    base, edits = _state(bd)
    if not edits:
        raise InvalidEdit("sin_ediciones")
    if key is None:
        edits = {}
    else:
        if key not in edits:
            raise InvalidEdit("linea_sin_editar")
        edits.pop(key)
    return _write(bd, base, edits)


def build_lines(bd: dict) -> list[dict]:
    """Líneas editables para la pantalla: valor efectivo + valor original + marca de editada."""
    base, edits = _state(bd)
    cur = bd.get("material_currency") or "USD"
    lines: list[dict] = []

    def add(key, section, label, qty, qty_unit, unit, total, o_qty, o_unit, o_total):
        e = edits.get(key, {})
        lines.append({
            "key": key, "section": section, "label": label,
            "qty": qty, "qtyUnit": qty_unit, "unitPrice": unit, "total": total,
            "currency": cur if section in ("material", "sobrante") else "ARS",
            "edited": bool(e), "deleted": bool(e.get("delete")),
            "editedFields": [f for f in ("qty", "price") if f in e],
            "original": {"qty": o_qty, "unitPrice": o_unit, "total": o_total},
        })

    eff = _effective(base, edits, cur, bd.get("mo_discount_pct") or 0, bd.get("discount_pct") or 0)
    o_bruto = round(base["material_m2"] * base["material_price_unit"])
    mat_deleted = bool(edits.get("material", {}).get("delete"))
    add("material", "material", bd.get("material_name") or "Material",
        eff["material_m2"] if not mat_deleted else 0, "m²", eff["material_price_unit"], eff["material_total_bruto"],
        base["material_m2"], base["material_price_unit"], o_bruto)
    if base["sobrante_m2"] and base["sobrante_total"]:
        sob_deleted = bool(edits.get("sobrante", {}).get("delete"))
        sob_unit = edits.get("sobrante", {}).get("price", eff["material_price_unit"])
        add("sobrante", "sobrante", "Sobrante recuperable",
            0 if sob_deleted else eff["sobrante_m2"], "m²", sob_unit, eff["sobrante_total"],
            base["sobrante_m2"], base["material_price_unit"], base["sobrante_total"])
    for i, it in enumerate(base["mo_items"]):
        e = edits.get(f"mo-{i}", {})
        q = e.get("qty", it["quantity"])
        u = e.get("price", it["unit_price"])
        add(f"mo-{i}", "flete" if _is_flete(it) else "mo", it.get("description") or "",
            q, "", u, round(u * q) if not e.get("delete") and ("qty" in e or "price" in e) else it["total"],
            it["quantity"], it["unit_price"], it["total"])
    for i, s in enumerate(base["sinks"]):
        e = edits.get(f"sink-{i}", {})
        q = e.get("qty", s["quantity"])
        u = e.get("price", s["unit_price"])
        add(f"sink-{i}", "pileta", s.get("name") or "Pileta", q, "u.", u, round(u * q),
            s["quantity"], s["unit_price"], round(s["unit_price"] * s["quantity"]))
    return lines


def without_edits(bd: dict | None) -> dict:
    """Breakdown tal como lo calculó el sistema (sin las correcciones a mano vigentes).

    Para leer las OPCIONES del presupuesto (tomas, piletas, anafe…) antes de recalcular: una
    cantidad corregida en una línea no es una opción del presupuesto y no debe filtrarse al
    cálculo nuevo."""
    bd = bd or {}
    if not active_edits(bd):
        return bd
    return restore_line(bd)
