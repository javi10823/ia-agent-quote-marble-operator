"""Variante de material pedida en el brief (Leather / Fiamatado).

El modelo a veces arma el pedido de cálculo con la variante base ("Negro Brasil Extra")
aunque el brief pida "Negro Brasil Leather" (otro SKU y otro precio). El código no
confía en eso: si el brief pide la variante pegada al nombre del material y el pedido
no la trae, la fuerza, siempre que el catálogo confirme que esa variante existe.
Función pura: el buscador de catálogo se inyecta.
"""
from __future__ import annotations

import re
from typing import Callable

VARIANTS = ("leather", "fiamatado")
_NOISE = {"granito", "granitos", "extra", "esp", "2esp", "cm", "mm", "pulido", "mate"}


def family_of(material: str | None) -> str:
    """'GRANITO NEGRO BRASIL EXTRA' -> 'negro brasil'; 'GRANITO GRIS PERLA 2 ESP' -> 'gris perla'."""
    words = re.findall(r"[a-záéíóúñ0-9]+", (material or "").lower())
    keep = [w for w in words if w not in _NOISE and not re.fullmatch(r"\d+(mm|cm)?", w)]
    return " ".join(keep)


def brief_variant_for_family(brief: str | None, family: str) -> str | None:
    """Variante que el brief pide para esa familia, o None.

    Solo cuenta si TODAS las menciones de la familia traen la misma variante pegada al
    nombre (a lo sumo una palabra en el medio: "negro brasil extra leather"). Si una
    mención la trae y otra no (dos materiales en el mismo brief), es ambiguo: None.
    """
    if not brief or not family:
        return None
    fam = r"\s+".join(re.escape(w) for w in family.split())
    pattern = re.compile(rf"{fam}(?:(?:\s+\w+)?\s+(?P<v>{'|'.join(VARIANTS)})\b)?")
    found = [m.group("v") for m in pattern.finditer(brief.lower())]
    if not found or None in found or len(set(found)) != 1:
        return None
    return found[0]


def forced_material_variant(
    input_material: str | None,
    brief_text: str | None,
    find_material: Callable[[str], dict],
) -> str | None:
    """Material con la variante que pidió el brief, o None si no hay que cambiar nada."""
    current = (input_material or "").lower()
    family = family_of(input_material)
    if not family or any(v in current for v in VARIANTS):
        return None
    variant = brief_variant_for_family(brief_text, family)
    if not variant:
        return None
    candidate = f"Granito {family.title()} {variant.title()}"
    try:
        found = find_material(candidate) or {}
    except Exception:  # noqa: BLE001
        return None
    # El catálogo tiene que confirmar la variante: "Negro Brasil Fiamatado" no existe y
    # el buscador difuso lo manda a otro material.
    if variant not in str(found.get("name") or "").lower() or family not in str(found.get("name") or "").lower():
        return None
    return candidate
