"""Cambiar las opciones del presupuesto (pileta, anafe, tomas, regrueso, colocación) y recalcular por código.

Esas opciones son del presupuesto entero, no de una pieza. Antes solo se podían cambiar pidiéndoselo al
chat y que el modelo volviera a llamar al cálculo. Acá se reconstruye la entrada del cálculo a partir del
desglose guardado + el despiece confirmado, se aplican los cambios del operador y se vuelve a llamar al
calculador (determinístico). Sin cambios, el resultado tiene que ser idéntico al guardado.
"""
from __future__ import annotations

import copy

from app.core import company_config
from app.core.company_config import get as cfg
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
        sin_pileta = bd.get("pileta") and bd.get("pileta_qty") == 0 and not opts["pileta_qty"]
        calc_input["pileta_qty"] = 0 if sin_pileta else opts["pileta_qty"] or 1
    if (
        calc_input.get("pileta") == "empotrada_johnson"
        and opts["pileta_modelo"]
        and not calc_input.get("pileta_sku")
    ):
        calc_input["pileta_sku"] = opts["pileta_modelo"]


# Lo que calculate_quote guarda solo para poder reproducir el presupuesto: no le aporta nada al modelo.
CLAVES_DEL_PEDIDO = (
    "discount_pct_pedido", "edificio_otros_m2", "flete_qty", "pulido_ml", "buna", "faldon_recto", "pileta_modelos",
)


def descuento_automatico(bd: dict) -> bool:
    """True si el desglose sabe que su descuento lo pusieron las reglas (arquitecta / cantidad) y no el operador."""
    return "discount_pct_pedido" in bd and not bd["discount_pct_pedido"] and bool(bd.get("discount_pct"))


def descuento_dudoso(bd: dict) -> bool:
    """Desglose viejo cuyo descuento coincide con el que habrían dado las reglas: no se sabe si fue a mano."""
    if "discount_pct_pedido" in bd or not bd.get("discount_pct"):
        return False
    from app.modules.agent.tools.catalog_tool import check_architect

    moneda, por_defecto = ("imported", 5) if bd.get("material_currency") == "USD" else ("national", 8)
    if float(bd["discount_pct"]) != float(cfg(f"discount.{moneda}_percentage", por_defecto)):
        return False
    arq = check_architect(bd.get("client_name") or "")
    if arq.get("found") and arq.get("discount", True):
        return True
    return not bd.get("is_edificio") and (bd.get("material_m2") or 0) > cfg("discount.min_m2_threshold", 6)


def carry_price_inputs(bd: dict, data: dict) -> None:
    """Datos que cambian el precio y que se piden al calculador: descuento, m² de la obra, fletes, pulido,
    terminaciones del frente y modelos de pileta.

    Los desgloses nuevos los guardan; en los viejos se leen solo de donde no hay ambigüedad (renglones de MO,
    `edificio_total_m2`, piletas). `bd` tiene que venir sin correcciones a mano (`without_edits`).
    """
    items = {str(m.get("description") or "").lower(): m.get("quantity") for m in bd.get("mo_items") or []}

    # Descuento: el automático NO se copia (lo vuelven a decidir las reglas para el material nuevo).
    if "discount_pct_pedido" in bd:
        data.pop("discount_pct", None)
        if bd["discount_pct_pedido"]:
            data["discount_pct"] = bd["discount_pct_pedido"]
    else:
        if bd.get("discount_pct"):
            data["discount_pct"] = bd["discount_pct"]
        ed = bd.get("edificio_descuento")
        # Descuento de edificio por debajo del umbral: solo pudo haberse pedido a mano.
        if ed and (bd.get("edificio_total_m2") or 0) <= cfg("discount.building_min_m2_threshold", 15):
            data["discount_pct"] = ed["pct"]

    if bd.get("is_edificio"):
        otros = bd.get("edificio_otros_m2")
        if otros is None:
            otros = (bd.get("edificio_total_m2") or 0) - (bd.get("material_m2") or 0)
        if otros > 0.001:
            data["edificio_otros_m2"] = round(otros, 2)

    fletes = next((q for d, q in items.items() if d.startswith("flete")), None)
    por_defecto = company_config.fletes_edificio_por_defecto() if bd.get("is_edificio") else 1
    if fletes and int(fletes) != por_defecto:
        data["flete_qty"] = int(fletes)

    if items.get("pulido de cantos x ml"):
        data["pulido"] = True
        data["pulido_ml"] = items["pulido de cantos x ml"]

    if "buña" in items or bd.get("buna"):
        data["buna"] = True
    if bd.get("faldon_recto") or (
        "armado frentín" in items and "corte 45" not in items and not bd.get("inglete")
        and cfg("frentin.corte45_siempre", True)
    ):
        data["faldon_recto"] = True
    # «Sin frentín» dicho a mano con piezas de faldón: sin esto el calculador lo vuelve a prender solo.
    if bd.get("frentin") is False and any(
        str(p.get("description") or "").lower().startswith(("faldón", "faldon"))
        for p in bd.get("piece_details") or []
    ):
        data["frentin"] = False
    for k in ("frentin_ml_sin_respaldo", "regrueso_ml_sin_respaldo"):
        if bd.get(k):
            data[k] = True

    if bd.get("pileta") == "empotrada_johnson":
        modelos = bd.get("pileta_modelos")
        if modelos is None:
            sinks = bd.get("sinks") or []
            if len(sinks) > 1 and sum(s.get("quantity") or 0 for s in sinks) == bd.get("pileta_qty"):
                modelos = [{"sku": s.get("name"), "quantity": s.get("quantity")} for s in sinks]
        if modelos:
            data["pileta_modelos"] = copy.deepcopy(modelos)


def completar_integradas(bd: dict, calc_input: dict) -> None:
    """Un cálculo de antes cobró la integrada como «agujero y pegado»: un presupuesto NUEVO derivado de él la cobra bien.

    Solo si lo último que confirmó el operador es «Integrada» y el desglose no la tiene. El tipo y el modelo de la otra pileta no se tocan."""
    from app.modules.quote_engine.context_requirements import servicios_confirmados

    if es_integrada(calc_input.get("pileta")) or calc_input.get("pileta_integradas"):
        return
    agg = servicios_confirmados(bd)
    if es_integrada(agg["pileta"]):
        calc_input["pileta"] = agg["pileta"]
        calc_input.pop("pileta_sku", None)
    elif not agg.get("pileta_integradas"):
        return
    calc_input["pileta_qty"] = agg["pileta_qty"]
    calc_input["pileta_integradas"] = agg.get("pileta_integradas") or {}


def piezas_cobradas(bd: dict) -> list[dict]:
    """Las piezas que el desglose está cobrando, en el formato que pide `calculate_quote`."""
    pieces: list[dict] = []
    for pd in bd.get("piece_details") or []:
        piece = {"description": pd["description"], "largo": pd["largo"]}
        if pd.get("dim2"):
            # dim2 is prof for mesadas, alto for zócalos
            desc_lower = pd["description"].lower()
            if "zócalo" in desc_lower or "zocalo" in desc_lower:
                piece["alto"] = pd["dim2"]
            else:
                piece["prof"] = pd["dim2"]
        # El cálculo junta las piezas iguales en una con cantidad, y el m² de
        # planilla no sale de largo × prof: sin esto se cobra de menos.
        if pd.get("quantity"):
            piece["quantity"] = pd["quantity"]
        if pd.get("override"):
            piece["m2_override"] = pd.get("m2_exacto") or pd.get("m2")
        pieces.append(piece)
    return pieces


def _medida(largo, otro) -> tuple | None:
    """Clave de tamaño de una pieza, sin importar el orden de los lados."""
    largo, otro = (v.get("valor") if isinstance(v, dict) else v for v in (largo, otro))
    try:
        return tuple(sorted((round(float(largo), 2), round(float(otro), 2))))
    except (TypeError, ValueError):
        return None


def derivadas_cobradas(bd: dict, piezas_despiece: list[dict]) -> list[dict]:
    """Las piezas armadas al confirmar (alzada, patas) que se están cobrando y no están en el despiece.

    Si el despiece ya tiene ese tipo de pieza en ese sector (con otra medida), manda el despiece: sumarla la
    cobraría dos veces. Después, por medida: solo vuelve lo que está confirmado Y cobrado.
    """
    def sectores(clave_bd: str) -> list[dict]:
        return (bd.get(clave_bd) or {}).get("sectores") or []

    ya_estan = {(sec.get("id"), t.get("_derived_kind"))
                for sec in sectores("dual_read_result") for t in sec.get("tramos") or []}
    confirmadas: dict[tuple, int] = {}
    for sec in sectores("verified_measurements"):
        for t in sec.get("tramos") or []:
            clave = _medida(t.get("largo_m"), t.get("ancho_m"))
            if t.get("_derived_kind") and clave and (sec.get("id"), t.get("_derived_kind")) not in ya_estan:
                confirmadas[clave] = confirmadas.get(clave, 0) + int(t.get("quantity") or 1)

    def unidades(piezas: list[dict], clave: tuple) -> int:
        return sum(int(p.get("quantity") or 1) for p in piezas
                   if _medida(p.get("largo"), p.get("prof") or p.get("alto")) == clave)

    cobradas, extra = piezas_cobradas(bd), []
    for clave, n in confirmadas.items():
        faltan = min(n, unidades(cobradas, clave) - unidades(piezas_despiece, clave))
        for p in cobradas:
            if faltan > 0 and _medida(p.get("largo"), p.get("prof") or p.get("alto")) == clave:
                q = min(faltan, int(p.get("quantity") or 1))
                extra.append({**p, "quantity": q})
                faltan -= q
    return extra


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
        data["pileta_qty"] = 0 if bd.get("pileta_qty") == 0 and not opts["pileta_qty"] else opts["pileta_qty"] or 1
        # El modelo ya elegido se vuelve a resolver contra el catálogo por su nombre.
        if opts["pileta_modelo"] and bd["pileta"] == "empotrada_johnson":
            data["pileta_sku"] = opts["pileta_modelo"]
    carry_price_inputs(bd, data)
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
    if "pileta" in changes or changes.get("pileta_qty") is not None:
        data.pop("pileta_modelos", None)  # lo que elige ahora el operador manda sobre el reparto por modelo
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
