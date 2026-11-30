"""Varios modelos de pileta en un mismo brief ("17 O340L y 2 E50/18").

El calculador cobra un solo modelo por pedido (`pileta_sku` × `pileta_qty`). Cuando el brief
nombra dos o más modelos con su cantidad, el código arma la lista (sku + cantidad) leyendo el
brief contra el catálogo de piletas: el modelo no inventa cantidades ni precios.
Función pura: el catálogo se pasa como lista.
"""
from __future__ import annotations

import re


def _tokens(item: dict) -> set[str]:
    """Cómo se escribe el modelo en un brief: el SKU y el nombre sin 'PILETA JOHNSON'."""
    sku = str(item.get("sku") or "").upper().strip()
    name = str(item.get("name") or "").upper()
    short = re.sub(r"^\s*PILETA\s+(?:JOHNSON\s+)?", "", name).strip()
    out = {t for t in (sku, short) if len(t) >= 3}
    return out


def extract_pileta_modelos(text: str | None, sinks_catalog: list[dict]) -> list[dict]:
    """[{"sku", "quantity"}] si el texto nombra DOS O MÁS modelos de pileta con cantidad; si no, [].

    Un solo modelo no se toca: lo resuelve el camino de siempre (`pileta_sku` × `pileta_qty`).
    """
    if not text or not sinks_catalog:
        return []
    up = re.sub(r"\s+", " ", text.upper())
    # Tokens más largos primero: "O340L" gana a "O340"; un lugar del texto cuenta una sola vez.
    candidates = sorted(
        ((tok, item) for item in sinks_catalog for tok in _tokens(item)),
        key=lambda t: -len(t[0]),
    )
    taken: list[tuple[int, int]] = []
    found: dict[str, int] = {}
    for tok, item in candidates:
        pat = re.compile(
            rf"(?<![A-Z0-9])(\d{{1,3}})\s*(?:X\s*)?(?:PILETAS?\s+)?(?:JOHNSON\s+)?{re.escape(tok)}(?![A-Z0-9])"
        )
        for m in pat.finditer(up):
            span = m.span()
            if any(not (span[1] <= a or span[0] >= b) for a, b in taken):
                continue
            qty = int(m.group(1))
            if qty <= 0:
                continue
            taken.append(span)
            sku = str(item.get("sku"))
            found[sku] = found.get(sku, 0) + qty
    if len(found) < 2:
        return []
    return [{"sku": sku, "quantity": q} for sku, q in found.items()]
