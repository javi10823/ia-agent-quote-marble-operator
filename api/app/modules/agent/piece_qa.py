"""Chat enfocado en UNA pieza del despiece.

Antes la web no mandaba qué pieza se había elegido: Valentina recibía «¿de dónde sale eso?» suelto y
respondía con el flujo entero (estado interno, tablas en markdown). Ahora el mensaje trae
`[PIEZA_CHAT:<id>]`; el código arma el contexto de esa pieza y el modelo contesta SIN herramientas:
no puede calcular, editar ni generar nada. Lo puro (marcador y contexto) está acá y se testea.
"""
from __future__ import annotations

import re

MARKER = re.compile(r"^\s*\[PIEZA_CHAT:([^\]\s]+)\]\s*(.*)$", re.DOTALL)

SYSTEM = (
    "Sos Valentina, asistente de un operador de una marmolería. Respondés en español rioplatense, "
    "con voseo, en 2 a 6 líneas, sobre UNA sola pieza del despiece. Usá solo los datos que te paso: "
    "la pieza, el material y el pedido original. Si preguntan de dónde sale una medida, indicá si "
    "viene del pedido (citá la línea), de un plano o si la puso el operador; si no lo sabés, decilo. "
    "No uses tablas, títulos, listas largas ni formato markdown (nada de asteriscos ni negritas): solo texto plano. No hables de «modo patch», «documentos», «Paso 2» ni "
    "de ningún estado interno. No calcules precios ni recalcules el presupuesto. Si piden un cambio, "
    "decí que lo hagan desde la fila de la pieza y que después hay que volver a confirmar el despiece para recalcular."
)


def parse_piece_chat(message: str | None) -> tuple[str, str] | None:
    """('t1', 'de dónde sale eso?') si el mensaje es de un chat de pieza; si no, None."""
    m = MARKER.match(message or "")
    if not m:
        return None
    return m.group(1), m.group(2).strip()


def build_piece_context(piece: dict | None, quote: dict, brief: str | None) -> str:
    """Texto con lo que Valentina puede usar. Sin estado interno del flujo."""
    if not piece:
        return "No encuentro esa pieza en el despiece actual."
    ancho = piece.get("depth_mm")
    largo = piece.get("width_mm")
    medidas = f"{largo / 1000:g} x {ancho / 1000:g} m" if largo and ancho else "sin medida"
    lines = [
        f"PIEZA: {piece.get('label') or piece.get('id')} (tipo {piece.get('type')}, cantidad {piece.get('quantity', 1)})",
        f"MEDIDAS: {medidas}",
        f"ORIGEN: {piece.get('origin') or 'IA'}"
        + (" · editada por el operador" if piece.get("edited") else ""),
    ]
    if piece.get("needs_review"):
        lines.append(f"A VERIFICAR: {piece.get('review_reason') or 'sí'}")
    if piece.get("extracted_from"):
        lines.append(f"LEÍDA DE: {piece.get('extracted_from')}")
    lines.append(f"MATERIAL: {quote.get('material') or 'sin definir'}")
    if quote.get("localidad"):
        lines.append(f"LOCALIDAD: {quote['localidad']}")
    if brief:
        lines.append("PEDIDO ORIGINAL DEL OPERADOR:\n" + brief.strip()[:4000])
    return "\n".join(lines)
