"""Un presupuesto armado desde texto con varios materiales calcula SU despiece y SU material.

El despiece confirmado por el operador ya separó el material principal de los demás
(`otros_materiales`). Pero al armar `calculate_quote` el modelo releía todo el brief y a veces
calculaba con las piezas y el material de OTRO (prueba 30/11: confirmó 7 piezas de Silestone y
el cálculo salió con las 3 piezas de Purastone del baño). En ese caso el código manda: las piezas
y el material salen de la tarjeta confirmada, no de lo que arme el modelo. Función pura.
"""
from __future__ import annotations

from typing import Callable


def enforce_text_card(
    inputs: dict,
    dual_read: dict | None,
    quote_material: str | None,
    calc_pieces_fn: Callable[[dict | None], list[dict]],
    bd: dict | None = None,
) -> list[str]:
    """Pisa `inputs['pieces']` y `inputs['material']` y devuelve qué cambió (para el log).

    Dos casos: (1) el pedido trae varios materiales (`otros_materiales`): piezas y material del despiece confirmado;
    (2) el presupuesto es de un pedido por ambiente (`bd["ambiente"]`): las piezas (con sus zócalos) y el borde
    (regrueso / frentín) salen del despiece que el operador confirmó, no de lo que el modelo escribió al armar la
    llamada: si omitió el zócalo o el regrueso, o pasó un regrueso que el operador sacó en el Paso 2, manda el despiece."""
    notes: list[str] = []
    # Plano repartido por material: el modelo ve el PDF entero y puede calcular con piezas de otro presupuesto.
    reparto = (bd or {}).get("reparto_plano")
    if not isinstance(dual_read, dict) or (dual_read.get("source") != "TEXT" and not reparto):
        return notes
    por_ambiente = bool(reparto or (bd or {}).get("ambiente"))
    if not dual_read.get("otros_materiales") and not por_ambiente:
        return notes
    pieces = calc_pieces_fn(dual_read)
    if pieces and pieces != inputs.get("pieces"):
        notes.append(f"piezas: {len(inputs.get('pieces') or [])} del modelo -> {len(pieces)} del despiece confirmado")
        inputs["pieces"] = pieces
    if por_ambiente and any("borde" in (s or {}) for s in dual_read.get("sectores") or []):
        # El operador contestó el borde en el Paso 2 (se guardó en el sector): regrueso/frentín salen de ahí.
        for marca in ("regrueso", "frentin"):
            ml = float((bd or {}).get(f"{marca}_ml") or 0)
            quiere = bool((bd or {}).get(marca)) and ml > 0
            if quiere:
                if not inputs.get(marca) or abs(float(inputs.get(f"{marca}_ml") or 0) - ml) > 0.005:
                    notes.append(f"{marca}: {inputs.get(marca)!r}/{inputs.get(f'{marca}_ml')!r} del modelo -> {ml} ml del Paso 2")
                inputs[marca], inputs[f"{marca}_ml"] = True, ml
            elif inputs.get(marca) or inputs.get(f"{marca}_ml"):
                notes.append(f"{marca}: {inputs.get(marca)!r}/{inputs.get(f'{marca}_ml')!r} del modelo -> se quita (el Paso 2 dice «No lleva»)")
                inputs.pop(f"{marca}_ml", None)
                inputs[marca] = False
    if reparto:
        # solo se corrige si usó el material de OTRO presupuesto del plano; si el operador pidió otro, manda lo suyo
        pedido = str(inputs.get("material") or "").strip().lower()
        otros = {str(m).strip().lower() for m in reparto.get("materiales") or []}
        if quote_material and pedido != quote_material.strip().lower() and pedido in otros:
            notes.append(f"material: {inputs.get('material')!r} es de otro presupuesto del plano -> {quote_material!r}")
            inputs["material"] = quote_material
        return notes
    if not dual_read.get("otros_materiales"):
        return notes
    material = dual_read.get("material_principal") or quote_material
    if material and str(inputs.get("material") or "").strip().lower() != str(material).strip().lower():
        notes.append(f"material: {inputs.get('material')!r} del modelo -> {material!r} del despiece confirmado")
        inputs["material"] = material
    return notes
