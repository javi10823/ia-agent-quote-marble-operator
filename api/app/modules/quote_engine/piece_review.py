"""Qué piezas del despiece el operador tiene que verificar sí o sí.

La IA a veces inventa medidas al leer planos. En vez de mostrar todo igual de
"seguro", el código marca lo que no tiene respaldo:
- UNANCHORED: la medida no figura entre las cotas escritas en el plano.
- CONFLICTO / DUDOSO: las dos lecturas no coinciden o la IA no estaba segura.
Y a nivel plano: si el plano no tenía texto (foto o PDF escaneado) ninguna medida
pudo contrastarse con cotas, y se avisa.
Función pura: sin DB ni LLM.
"""
from __future__ import annotations

_REASONS = {
    "CONFLICTO": "Las dos lecturas del plano no coinciden",
    "DUDOSO": "La IA no estaba segura de esta medida",
}

NO_TEXT_WARNING = (
    "El plano no tiene texto legible (foto o PDF escaneado): las medidas las leyó "
    "solo la IA y no se pudieron contrastar con cotas. Verificá cada una contra el plano."
)


def _field_reason(field) -> str | None:
    if not isinstance(field, dict):
        return None
    status = field.get("status")
    if status == "UNANCHORED":
        return field.get("unanchored_reason") or "La medida no figura en las cotas del plano"
    if status == "CONFLICTO":
        return _conflicto(field.get("opus"), field.get("sonnet"))
    if status == "DUDOSO" and field.get("motivo"):
        return field["motivo"]
    return _REASONS.get(status or "")


def _conflicto(a, b) -> str:
    """El motivo de un conflicto, con lo que dijo cada lectura."""
    base = _REASONS["CONFLICTO"]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return f"{base}: {_fmt_m(a)} m y {_fmt_m(b)} m"
    return base


def tramo_review_reason(tramo: dict) -> str | None:
    """Motivo para verificar un tramo, o None. Si el operador ya lo editó a mano
    (no viene del brief) se da por verificado."""
    if tramo.get("_manual") and not tramo.get("_from_text"):
        return None
    for key in ("largo_m", "ancho_m"):
        reason = _field_reason(tramo.get(key))
        if reason:
            return reason
    return None


def zocalo_review_reason(zocalo: dict) -> str | None:
    if zocalo.get("status") == "UNANCHORED":
        return zocalo.get("unanchored_reason") or "La medida no figura en las cotas del plano"
    if zocalo.get("status") == "CONFLICTO":
        if "opus_alto_m" in zocalo:
            return _conflicto(zocalo.get("opus_alto_m"), zocalo.get("sonnet_alto_m"))
        return _conflicto(zocalo.get("opus_ml"), zocalo.get("sonnet_ml"))
    if zocalo.get("status") == "DUDOSO" and zocalo.get("motivo"):
        return zocalo["motivo"]
    return _REASONS.get(zocalo.get("status") or "")


def plan_warnings(dual_read: dict | None, pedido_aviso: str | None = None) -> list[str]:
    """`pedido_aviso`: el aviso de un pedido por ambiente (`pedido.aviso_del_pedido`). Si viene (aunque sea vacío), reemplaza
    al de «otros presupuestos» de la tarjeta, que cuenta ambientes como si fueran materiales."""
    from app.modules.quote_engine.vision_cotas import area_warning

    warnings = list((dual_read or {}).get("avisos_lectura") or [])
    if (dual_read or {}).get("sin_texto_en_plano"):
        warnings.append(NO_TEXT_WARNING)
    area = area_warning(dual_read)
    if area:
        warnings.append(area)
    warnings.extend(_otros_materiales_warnings(dual_read))
    warnings.extend(_otros_presupuestos_warnings(dual_read, por_ambiente=pedido_aviso is not None))
    if pedido_aviso:
        warnings.append(pedido_aviso)
    return warnings


def _otros_presupuestos_warnings(dual_read: dict | None, por_ambiente: bool = False) -> list[str]:
    """El brief pedía varios materiales: se armó un presupuesto por material. En un pedido por ambiente el aviso lo
    arma `aviso_del_pedido` con los presupuestos reales: acá no se cuenta nada."""
    dr = dual_read or {}
    out = []
    otros = [] if por_ambiente else (dr.get("otros_presupuestos") or [])
    if otros:
        nombres = ", ".join(str(o.get("material") or o.get("nombre")) for o in otros)
        n = len(otros)
        resto = "El otro presupuesto está" if n == 1 else f"Los otros {n} presupuestos están"
        out.append(
            f"El pedido tiene {n + 1} materiales y se armó un presupuesto por cada uno. Este es solo uno. "
            f"{resto} aparte ({nombres}): lo ves en el menú «Variantes» de arriba."
        )
    if dr.get("flete_en_principal"):
        out.append(
            "El flete de la obra se cobra una sola vez, en el presupuesto principal: "
            "este presupuesto no lo incluye."
        )
    fallidos = dr.get("otros_presupuestos_fallidos") or []
    if fallidos:
        out.append(
            "No se pudo armar el presupuesto de: " + ", ".join(str(f) for f in fallidos)
            + ". Hacelo a mano con esas piezas."
        )
    return out


def _fmt_m(v) -> str:
    if not isinstance(v, (int, float)):
        return "?"
    txt = f"{float(v):.3f}"
    if txt.endswith("0"):  # 0.100 -> 0,10 · 0.805 se conserva
        txt = txt[:-1]
    return txt.replace(".", ",")


def _otros_materiales_warnings(dual_read: dict | None) -> list[str]:
    """El brief nombró otro material para algunas piezas: este presupuesto calcula uno solo."""
    out = []
    for o in (dual_read or {}).get("otros_materiales") or []:
        piezas = ", ".join(
            f"{_fmt_m(p.get('largo'))} x {_fmt_m(p.get('prof') if p.get('prof') else p.get('alto'))}"
            + (f" (x{p['quantity']})" if (p.get("quantity") or 1) > 1 else "")
            for p in o.get("piezas") or []
        )
        out.append(
            f"El brief también pide {o.get('material')}: esas piezas ({piezas}) NO están en este "
            "presupuesto, que calcula un solo material. Hacé un presupuesto aparte para ese material."
        )
    return out
