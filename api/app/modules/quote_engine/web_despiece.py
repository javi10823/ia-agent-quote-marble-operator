"""Despiece de los presupuestos que arma el chatbot (source="web").

El chatbot manda las piezas que contó el cliente (`Quote.pieces`) y el presupuesto se calcula
al crearse, pero nunca pasa por la lectura de plano: no tiene `dual_read_result`. La pantalla de
despiece lee solo de ahí, así que mostraba «0 piezas» sin error y no se podía confirmar ni
agregar piezas a mano (bug visto el 02/12/2026 en un pedido de cocina del chatbot).

Este módulo arma ese despiece con el mismo adaptador que usan los briefs de texto, así el
operador ve y edita las piezas del cliente igual que en cualquier otro presupuesto.
"""
from __future__ import annotations

from app.modules.quote_engine.text_parser import parsed_pieces_to_card

SIN_MEDIDAS_WARNING = "El pedido del chatbot no trae medidas: cargá las piezas a mano."


def _empty_card() -> dict:
    """Despiece vacío pero editable: con un sector, «agregar pieza» funciona."""
    return {
        "sectores": [{"id": "sector_1", "tipo": "cocina", "tramos": [], "ambiguedades": [], "_manual": True}],
        "requires_human_review": False,
        "otros_materiales": [],
        "material_principal": None,
        "conflict_fields": [],
        "source": "TEXT",
        "view_type": "texto",
        "view_type_reason": "Pedido del chatbot sin medidas",
        "m2_warning": None,
        "_retry": True,
    }


def card_from_web_pieces(pieces: list | None, material: str | None) -> dict:
    """Despiece desde las piezas del chatbot (`{description, largo, prof, alto}`, en metros).

    Siempre devuelve un despiece: si no hay ninguna mesada válida, uno vacío y editable.
    """
    valid = [dict(p) for p in pieces or [] if isinstance(p, dict)]
    card = parsed_pieces_to_card({"pieces": valid}, material) if valid else None
    if card is None:
        return _empty_card()
    card["view_type_reason"] = "Piezas que cargó el cliente en el chatbot"
    return card
