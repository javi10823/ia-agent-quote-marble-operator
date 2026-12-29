"""Chat de ayuda de cada paso (Contexto, Despiece, Cálculo, PDF).

Principio (auditoría del chat de Valentina, 12/12): el chat de un paso EXPLICA y ORIENTA, no ejecuta.
Los cambios se hacen con los controles del paso (formulario, tabla, editor de líneas, botón).
Por eso este camino:
  - no recibe herramientas (no puede calcular, editar ni generar documentos),
  - no usa el plano ni el historial del agente,
  - no guarda nada en `quote.messages`.
Lo puro (clasificación, textos fijos, contexto) está acá y se testea sin modelo.
"""
from __future__ import annotations

import re
import unicodedata

HELP_SCOPES = frozenset({"contexto", "despiece", "calculo", "pdf"})

# Qué botón hay que apretar en cada paso (con el nombre que tiene en la pantalla).
_BOTON = {
    "contexto": "«Confirmar y pasar a despiece →»",
    "despiece": "«Confirmar y seguir →»",
    "calculo": "«Confirmar y generar PDF →»",
    "pdf": "«Generar PDF»",
}

# «Avanzar» es un mensaje hecho SOLO de estas palabras. Con cualquier otra cosa («dale, poné
# pileta empotrada») no lo es: contestarle «seguí» deja creer que el cambio quedó hecho.
_PALABRAS_DE_AVANCE = frozenset("""
    dale ok oka okey okay listo si bueno perfecto genial barbaro joya buenisimo excelente gracias muchas
    mil segui seguir sigamos sigue continua continuar calcula calcular avanza avanzar avancemos adelante
    hacelo confirma confirmo confirmar confirmado vamos nomas y con eso asi esta bien todo para por favor
""".split())
# Al menos una tiene que ser de avance (no alcanza con «no», «todo» o «eso»).
_NUCLEO = frozenset("""
    dale ok oka okey okay listo si bueno perfecto genial barbaro joya buenisimo excelente gracias bien
    segui seguir sigamos sigue continua continuar calcula calcular avanza avanzar avancemos adelante
    hacelo confirma confirmo confirmar confirmado vamos
""".split())

# Pedidos de cambio: verbo de acción (con sus «-le», «-me», «-lo») o «falta / sin / no quiere».
# Una pregunta («¿qué pasa si…?») no entra.
_CAMBIO = re.compile(
    r"\b(?:(?:sac|quit|agreg|cambi|modific|borr|elimin|actualiz|pon|met|sum)"
    r"(?:a|e|ar|er|as|es)?(?:le|me|lo|la|los|las|selo|sela)?"
    r"|saques?|pongas?|agregues?|cambies?|quites?|correg[ií]\w*|corrig\w*)\b"
    r"|\b(?:falta|faltan|sin)\s+(?:el|la|los|las|un|una)?\s*"
    r"(?:anafe|pileta|bacha|flete|colocacion|zocalo|toma|frentin|faldon|regrueso|pulido)"
    r"|\bno\s+(?:quiere|lleva|va)\b",
)

_PIEZA = re.compile(r"^\s*\[PIEZA_CHAT:[^\]]*\]\s*", re.IGNORECASE)


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def es_scope_ayuda(scope: str | None) -> bool:
    return (scope or "").strip().lower() in HELP_SCOPES


def clasificar(mensaje: str | None) -> str:
    """'avanzar' | 'cambio' | 'pregunta'. Por reglas, sin IA."""
    original = _PIEZA.sub("", mensaje or "").strip().lower()
    m = _sin_tildes(original)
    if not m:
        return "pregunta"
    es_pregunta = "?" in m or "¿" in m or m.startswith(
        ("que ", "como ", "por que ", "porque ", "cuanto ", "cuando ", "donde ", "cual ", "quien ")
    ) or original.startswith("si ")  # «si le saco…» (condicional, sin tilde ni coma)
    if es_pregunta:
        return "pregunta"
    palabras = re.findall(r"[a-z0-9]+", m)
    if palabras and set(palabras) <= _PALABRAS_DE_AVANCE and set(palabras) & _NUCLEO:
        return "avanzar"
    if _CAMBIO.search(m):
        return "cambio"
    return "pregunta"


def texto_avanzar(scope: str) -> str:
    boton = _BOTON.get(scope, _BOTON["despiece"])
    return f"Cerrá este chat y apretá {boton} para continuar."


_DONDE_SE_CAMBIA = {
    "contexto": "Se cambia en el formulario: tocá el dato o respondé la duda, y después apretá "
                "«Confirmar y pasar a despiece →».",
    "despiece": "Se cambia en la tabla: tocá la celda de la pieza o usá «+ agregar pieza manualmente», "
                "y después apretá «Confirmar y seguir →».",
    "calculo": "Pileta, anafe, colocación, tomas y regrueso se cambian en «Opciones del presupuesto». "
               "Para sacar una línea o cambiar un precio usá «Editar líneas» (se pierde si después "
               "cambiás las opciones o el despiece). El material, en «Recotizar con otro material». "
               "Las medidas, en el Despiece.",
    "pdf": "Volvé al paso que corresponde (Contexto, Despiece o Cálculo) y cambialo ahí.",
}


def texto_cambio(scope: str) -> str:
    return "No cambié nada: desde este chat no puedo. " + _DONDE_SE_CAMBIA.get(scope, _DONDE_SE_CAMBIA["pdf"])


SYSTEM = (
    "Sos Valentina, asistente de un operador de una marmolería. Respondés en español rioplatense, "
    "con voseo, en 2 a 6 líneas y en texto plano: sin tablas, sin títulos y sin asteriscos ni "
    "negritas. Explicás de dónde sale un dato o un número usando SOLO lo que te paso abajo. Nunca "
    "inventes reglas, cuentas, factores, plazos, vigencias, porcentajes ni políticas de la "
    "marmolería: si el motivo o la cuenta no está escrito abajo, decí «no tengo ese dato». No "
    "calculás precios. No hiciste ni podés hacer ningún cambio: nunca digas «listo», «anotado» ni "
    "que pusiste, sacaste o cargaste algo; si piden un cambio, decí que se hace con los controles "
    "de la pantalla. Sí podés explicar en general qué significa un término del oficio (por ejemplo CORTE45 o pileta de apoyo), sin precios ni políticas. No hables de estados internos, «modo patch», documentos ni de pasos del sistema."
)


def _num(v, decimales: int = 0) -> str:
    """1234.5 → «1.234,50» (como se ve en la pantalla)."""
    try:
        txt = f"{float(v):,.{decimales}f}"
    except (TypeError, ValueError):
        return "sin definir"
    return txt.replace(",", "\0").replace(".", ",").replace("\0", ".")


def _linea_mo(item) -> str:
    if not isinstance(item, dict):
        return str(item)[:160]
    desc = str(item.get("description") or "")
    qty = item.get("quantity")
    es_coloc = "colocaci" in desc.lower()
    cant = f"{_num(qty, 2)} m²" if es_coloc else _num(qty, 0 if float(qty or 0).is_integer() else 2)
    linea = f"{desc}: {cant} × ${_num(item.get('unit_price'))} = ${_num(item.get('total'))}"
    if es_coloc:
        linea += " (se cobra por m² de las piezas, con un mínimo)"
    return linea


def _fmt(v) -> str:
    if v is None or v == "":
        return "sin definir"
    return str(v)


def _plata(v, moneda) -> str:
    return f"USD {_num(v)}" if moneda == "USD" else f"${_num(v)}"


def _lineas_de_plata(bd: dict) -> list[str]:
    """Todo lo que entra en el total además de la mano de obra."""
    moneda = bd.get("material_currency")
    out = []
    if bd.get("material_total"):
        out.append(f"MATERIAL COTIZADO: {_num(bd.get('material_m2'), 2)} m² × "
                   f"{_plata(bd.get('material_price_unit'), moneda)} = "
                   f"{_plata(bd.get('material_total_bruto') or bd['material_total'] + (bd.get('discount_amount') or 0), moneda)}")
    if bd.get("sobrante_total"):
        out.append(f"SOBRANTE: {_plata(bd['sobrante_total'], moneda)}")
    if bd.get("discount_amount"):
        out.append(f"DESCUENTO SOBRE {'MATERIAL' if bd.get('material_total') else 'PILETAS'}: {bd.get('discount_pct')}% = {_plata(bd['discount_amount'], moneda)}")
        if bd.get("material_total"):
            out.append(f"MATERIAL CON EL DESCUENTO: {_plata(bd['material_total'], moneda)}")
    if bd.get("mo_discount_amount"):
        out.append(f"DESCUENTO SOBRE MANO DE OBRA: ${_num(bd['mo_discount_amount'])}")
    sinks = [x for x in bd.get("sinks") or [] if isinstance(x, dict)]
    if sinks:
        out.append("PILETAS QUE SE VENDEN: " + "; ".join(
            f"{x.get('name')}: {x.get('quantity')} × ${_num(x.get('unit_price'))}" for x in sinks))
    return out


def _lineas_de_piezas(bd: dict) -> list[str]:
    from app.modules.agent.router import _extract_calc_pieces_from_dual_read
    piezas = _extract_calc_pieces_from_dual_read(bd.get("dual_read_result"))
    textos, suma = [], 0.0
    for p in piezas[:40]:
        try:
            largo, ancho = float(p["largo"]), float(p.get("prof") or p.get("alto") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        cant = p.get("quantity") or 1
        suma += largo * ancho * cant
        textos.append(f"{p.get('description')} {_num(largo, 2)} × {_num(ancho, 2)} m"
                      + (f" (×{cant})" if cant > 1 else ""))
    if not textos:
        return []
    return ["PIEZAS DEL DESPIECE: " + "; ".join(textos), f"SUMA DE LAS PIEZAS: {_num(suma, 2)} m²"]


def build_help_context(scope: str, quote, brief: str | None = None) -> str:
    """Texto con lo que Valentina puede usar en este paso. Sin plano, sin historial, sin estado interno."""
    bd = getattr(quote, "quote_breakdown", None) or {}
    lines = [
        f"PASO DE LA PANTALLA: {scope}",
        f"CLIENTE: {_fmt(getattr(quote, 'client_name', None))}",
        f"OBRA: {_fmt(getattr(quote, 'project', None))}",
        f"MATERIAL: {_fmt(getattr(quote, 'material', None) or bd.get('material_name'))}",
        f"LOCALIDAD: {_fmt(getattr(quote, 'localidad', None))}",
        f"PILETA: {_fmt(getattr(quote, 'pileta', None))}",
    ]
    # La columna arranca en False: solo «sí» dice algo.
    if getattr(quote, "anafe", None):
        lines.append("ANAFE: sí")
    if bd.get("delivery_days"):
        lines.append(f"PLAZO DE ENTREGA: {bd['delivery_days']}")
    if bd.get("material_m2"):
        lines.append(f"M² DE MATERIAL: {_num(bd['material_m2'], 2)}")
    merma = bd.get("merma")
    if isinstance(merma, dict) and merma:
        lines.append(f"MERMA: {'aplica' if merma.get('aplica') else 'no aplica'} — {_fmt(merma.get('motivo'))}")
    if bd.get("total_ars") or bd.get("total_usd"):
        lines.append(f"TOTAL: {_fmt(bd.get('total_ars'))} ARS / {_fmt(bd.get('total_usd'))} USD")
    lines += _lineas_de_plata(bd)
    # Antes del cálculo (o con el despiece reabierto) las medidas están solo en el despiece.
    if scope == "despiece" or not bd.get("material_m2"):
        lines += _lineas_de_piezas(bd)
    mo = bd.get("mo_items")
    if isinstance(mo, list) and mo:
        lines.append("MANO DE OBRA: " + "; ".join(_linea_mo(x) for x in mo[:20]))
    sectors = bd.get("sectors")
    if isinstance(sectors, list) and sectors:
        lines.append("SECTORES: " + "; ".join(str(x)[:160] for x in sectors[:20]))
    if brief:
        lines.append("PEDIDO ORIGINAL DEL OPERADOR (lo que escribió; no quiere decir que ya esté cargado "
                     "o respondido en la pantalla):\n" + brief.strip()[:3000])
    return "\n".join(lines)
