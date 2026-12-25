"""Cambiar las opciones del presupuesto (pileta, anafe, tomas, regrueso, colocación) y recalcular por código.

Esas opciones son del presupuesto entero, no de una pieza. Antes solo se podían cambiar pidiéndoselo al
chat y que el modelo volviera a llamar al cálculo. Acá se reconstruye la entrada del cálculo a partir del
desglose guardado + el despiece confirmado, se aplican los cambios del operador y se vuelve a llamar al
calculador (determinístico). Sin cambios, el resultado tiene que ser idéntico al guardado.
"""
from __future__ import annotations

import copy

from app.modules.quote_engine.pileta_tipo import VARIANTES_INTEGRADA, es_integrada

PILETA_TIPOS = ("empotrada_johnson", "empotrada_cliente", "apoyo", "integrada", *(f"integrada_{v}" for v in VARIANTES_INTEGRADA))


def current_options(bd: dict) -> dict:
    """Las opciones tal como están hoy en el desglose calculado."""
    tomas = 0
    for m in bd.get("mo_items") or []:
        desc = str(m.get("description", "")).lower()
        if "toma" in desc and "corriente" in desc:        # no confundir con «Flete + toma medidas»
            tomas += int(round(float(m.get("quantity") or 0)))
    sinks = bd.get("sinks") or []
    return {
        "pileta": bd.get("pileta") if sinks or bd.get("pileta") else None,
        "pileta_qty": sum(int(s.get("quantity") or 0) for s in sinks) or int(bd.get("pileta_qty") or 0),
        "pileta_modelo": (sinks[0].get("name") if sinks else None),
        "anafe": bool(bd.get("anafe")),
        "anafe_qty": int(bd.get("anafe_qty") or 0) if bd.get("anafe") else 0,
        "pileta_apoyo_extra": int(bd.get("pileta_apoyo_extra") or 0),
        "tomas_qty": tomas,
        "regrueso_ml": float(bd.get("regrueso_ml") or 0) if bd.get("regrueso") else 0.0,
        "colocacion": bool(bd.get("colocacion")),
    }


def carry_service_options(bd: dict, calc_input: dict) -> None:
    """Completa la entrada de un recálculo con lo que el desglose ya cobraba y que no vive en
    columnas ni en claves sueltas: tomas de corriente, cantidad de piletas y el modelo elegido.

    Sin esto, «recotizar con otro material» perdía la pileta y las tomas (cobraba de menos).
    """
    opts = current_options(bd)
    if opts["tomas_qty"] and not calc_input.get("tomas_qty"):
        calc_input["tomas_qty"] = opts["tomas_qty"]
    if opts["anafe_qty"] > 1 and calc_input.get("anafe") and not calc_input.get("anafe_qty"):
        calc_input["anafe_qty"] = opts["anafe_qty"]
    if opts["pileta_apoyo_extra"] and not calc_input.get("pileta_apoyo_extra"):
        calc_input["pileta_apoyo_extra"] = opts["pileta_apoyo_extra"]
    if bd.get("pileta_integradas") and not calc_input.get("pileta_integradas"):
        calc_input["pileta_integradas"] = dict(bd["pileta_integradas"])
    if calc_input.get("pileta") and not calc_input.get("pileta_qty"):
        calc_input["pileta_qty"] = opts["pileta_qty"] or 1
    if (
        calc_input.get("pileta") == "empotrada_johnson"
        and opts["pileta_modelo"]
        and not calc_input.get("pileta_sku")
    ):
        calc_input["pileta_sku"] = opts["pileta_modelo"]


def completar_integradas(bd: dict, calc_input: dict) -> None:
    """Un cálculo de antes cobró la integrada como «agujero y pegado»: un presupuesto NUEVO derivado de él la cobra bien.

    Solo si el Paso 2 dice «Integrada» y el desglose no la tiene. El tipo y el modelo de la otra pileta no se tocan."""
    from app.modules.quote_engine.context_requirements import servicios_del_quote, servicios_para_calculo

    if es_integrada(calc_input.get("pileta")) or calc_input.get("pileta_integradas"):
        return
    agg = servicios_para_calculo(servicios_del_quote(bd.get("servicios_por_ambiente"), bd))
    if es_integrada(agg["pileta"]):
        calc_input["pileta"] = agg["pileta"]
        calc_input.pop("pileta_sku", None)
    elif not agg.get("pileta_integradas"):
        return
    calc_input["pileta_qty"] = agg["pileta_qty"]
    calc_input["pileta_integradas"] = agg.get("pileta_integradas") or {}


def rebuild_input(bd: dict, calc_pieces: list[dict]) -> dict:
    """Entrada de `calculate_quote` equivalente a la que produjo el desglose `bd`."""
    opts = current_options(bd)
    has_faldon = any("faldón" in str(p.get("description", "")).lower()
                     or "faldon" in str(p.get("description", "")).lower() for p in calc_pieces)
    data: dict = {
        "client_name": bd.get("client_name"),
        "project": bd.get("project"),
        "material": bd.get("material_name"),
        "localidad": bd.get("localidad"),
        "plazo": bd.get("delivery_days") or "30 días",
        "colocacion": opts["colocacion"],
        "is_edificio": bool(bd.get("is_edificio")),
        "pieces": copy.deepcopy(calc_pieces),
        "anafe": opts["anafe"],
        "skip_flete": bool(bd.get("skip_flete")),
        "inglete": bool(bd.get("inglete")),
        "pulido": bool(bd.get("pulido")),
    }
    if bd.get("discount_pct"):
        data["discount_pct"] = bd["discount_pct"]
    if bd.get("mo_discount_pct"):
        data["mo_discount_pct"] = bd["mo_discount_pct"]
    if opts["tomas_qty"]:
        data["tomas_qty"] = opts["tomas_qty"]
    if opts["anafe_qty"] > 1:
        data["anafe_qty"] = opts["anafe_qty"]
    if opts["pileta_apoyo_extra"]:
        data["pileta_apoyo_extra"] = opts["pileta_apoyo_extra"]
    if bd.get("pileta_integradas"):
        data["pileta_integradas"] = dict(bd["pileta_integradas"])
    if opts["regrueso_ml"]:
        data["regrueso"] = True
        data["regrueso_ml"] = opts["regrueso_ml"]
        if bd.get("regrueso_ml_sin_respaldo"):
            data["regrueso_ml_sin_respaldo"] = True  # un recálculo no convierte el 1 por defecto en dato declarado
    if bd.get("frentin") and not has_faldon:
        data["frentin"] = True
        if bd.get("frentin_ml"):
            data["frentin_ml"] = bd["frentin_ml"]
            if bd.get("frentin_ml_sin_respaldo"):
                data["frentin_ml_sin_respaldo"] = True
    if bd.get("pileta"):
        data["pileta"] = bd["pileta"]
        data["pileta_qty"] = opts["pileta_qty"] or 1
        # El modelo ya elegido se vuelve a resolver contra el catálogo por su nombre.
        if opts["pileta_modelo"] and bd["pileta"] == "empotrada_johnson":
            data["pileta_sku"] = opts["pileta_modelo"]
    return data


def apply_options(data: dict, changes: dict) -> str | None:
    """Aplica los cambios del operador sobre la entrada. Devuelve un error o None."""
    if "anafe" in changes and changes["anafe"] is not None:
        data["anafe"] = bool(changes["anafe"])
    if "colocacion" in changes and changes["colocacion"] is not None:
        data["colocacion"] = bool(changes["colocacion"])
    if "tomas_qty" in changes and changes["tomas_qty"] is not None:
        n = int(changes["tomas_qty"])
        if n < 0:
            return "cantidad_invalida"
        if n:
            data["tomas_qty"] = n
        else:
            data.pop("tomas_qty", None)
    if "regrueso_ml" in changes and changes["regrueso_ml"] is not None:
        ml = float(changes["regrueso_ml"])
        if ml < 0:
            return "medida_invalida"
        data.pop("regrueso_ml_sin_respaldo", None)  # el operador declara los metros: ya hay respaldo
        if ml:
            data["regrueso"] = True
            data["regrueso_ml"] = ml
        else:
            data.pop("regrueso", None)
            data.pop("regrueso_ml", None)
    if "pileta" in changes:
        tipo = changes["pileta"]
        raw_qty = changes.get("pileta_qty")
        qty = int(raw_qty) if raw_qty is not None else int(data.get("pileta_qty") or 1)
        if qty < 1:
            return "cantidad_invalida"
        if tipo in (None, "", "ninguna"):
            for k in ("pileta", "pileta_qty", "pileta_sku", "pileta_integradas"):
                data.pop(k, None)
        elif tipo in PILETA_TIPOS:
            data["pileta"] = tipo
            data["pileta_qty"] = qty
            if tipo == "empotrada_johnson":
                sku = changes.get("pileta_sku")
                if not sku:
                    return "falta_modelo_pileta"
                data["pileta_sku"] = sku
            else:
                data.pop("pileta_sku", None)
        else:
            return "pileta_invalida"
    elif "pileta_qty" in changes and changes["pileta_qty"] is not None and data.get("pileta"):
        qty = int(changes["pileta_qty"])
        if qty < 1:
            return "cantidad_invalida"
        data["pileta_qty"] = qty
        if not data.get("pileta_sku") and data.get("pileta") == "empotrada_johnson":
            return "falta_modelo_pileta"
    return None
