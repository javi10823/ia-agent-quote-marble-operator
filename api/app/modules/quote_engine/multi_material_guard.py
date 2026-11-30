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
) -> list[str]:
    """Pisa `inputs['pieces']` y `inputs['material']` y devuelve qué cambió (para el log)."""
    notes: list[str] = []
    if not isinstance(dual_read, dict) or dual_read.get("source") != "TEXT":
        return notes
    if not dual_read.get("otros_materiales"):
        return notes
    pieces = calc_pieces_fn(dual_read)
    if pieces and pieces != inputs.get("pieces"):
        notes.append(f"piezas: {len(inputs.get('pieces') or [])} del modelo -> {len(pieces)} del despiece confirmado")
        inputs["pieces"] = pieces
    material = dual_read.get("material_principal") or quote_material
    if material and str(inputs.get("material") or "").strip().lower() != str(material).strip().lower():
        notes.append(f"material: {inputs.get('material')!r} del modelo -> {material!r} del despiece confirmado")
        inputs["material"] = material
    return notes
