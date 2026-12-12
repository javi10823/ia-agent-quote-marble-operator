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

# Qué botón hay que apretar en cada paso.
_BOTON = {
    "contexto": "«Confirmar y seguir →»",
    "despiece": "«Confirmar y seguir →»",
    "calculo": "«Confirmar y seguir →»",
    "pdf": "«Generar PDF»",
}

_AVANZAR = re.compile(
    r"^\s*(?:dale|ok|oka|okey|listo|seguí|segui|segu[ií]|continu[aá]|continuar|segu[ií]r|"
    r"calcul[aá]|calcular|avanz[aá]|adelante|hacelo|hac[eé]lo|confirm[oó]|confirmado|"
    r"sí|si|bueno|perfecto|genial|gracias)\b[\s\S]{0,40}$",
    re.IGNORECASE,
)

# Pedidos de cambio: verbo de acción + algo del presupuesto. Una pregunta («¿qué pasa si…?») no entra.
_CAMBIO = re.compile(
    r"\b(sac[aá]|saca|quit[aá]|agreg[aá]|agrega|cambi[aá]|cambia|modific[aá]|modifica|"
    r"pon[eé]|pone|borr[aá]|borra|elimin[aá]|actualiz[aá]|corregí|corregi|corrig[eé])\b",
    re.IGNORECASE,
)


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def es_scope_ayuda(scope: str | None) -> bool:
    return (scope or "").strip().lower() in HELP_SCOPES


def clasificar(mensaje: str | None) -> str:
    """'avanzar' | 'cambio' | 'pregunta'. Por reglas, sin IA."""
    m = (mensaje or "").strip()
    if not m:
        return "pregunta"
    es_pregunta = "?" in m or "¿" in m or _sin_tildes(m.lower()).startswith(
        ("que ", "como ", "por que ", "porque ", "cuanto ", "cuando ", "donde ", "cual ", "quien ")
    )
    if es_pregunta:
        return "pregunta"
    if _AVANZAR.match(m):
        return "avanzar"
    if _CAMBIO.search(m):
        return "cambio"
    return "pregunta"


def texto_avanzar(scope: str) -> str:
    boton = _BOTON.get(scope, _BOTON["despiece"])
    return f"Listo. Cerrá este chat y apretá {boton} para continuar."


def texto_cambio(scope: str) -> str:
    if scope == "contexto":
        return ("Eso se cambia en el formulario: tocá el campo y editalo. "
                "Después apretá «Confirmar y seguir →».")
    if scope == "despiece":
        return ("Eso se cambia en la tabla: tocá la celda de la pieza y editala. "
                "Después apretá «Confirmar y seguir →».")
    if scope == "calculo":
        return ("Desde acá no puedo cambiar el cálculo. Editá la línea que quieras en la tabla "
                "de esta pantalla; si es una pieza, volvé al despiece.")
    return "Desde acá no puedo cambiar nada. Volvé al paso que corresponde y editalo ahí."


SYSTEM = (
    "Sos Valentina, asistente de un operador de una marmolería. Respondés en español rioplatense, "
    "con voseo, en 2 a 6 líneas y en texto plano: sin tablas, sin títulos y sin asteriscos ni "
    "negritas. Explicás de dónde sale un dato o un número usando SOLO lo que te paso abajo; si no "
    "lo sabés, decilo. No calculás precios, no prometés cambios y no ejecutás nada: si piden un "
    "cambio, decí que se hace con los controles de la pantalla. No hables de estados internos, "
    "«modo patch», documentos ni de pasos del sistema."
)


def _fmt(v) -> str:
    if v is None or v == "":
        return "sin definir"
    return str(v)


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
    if bd.get("total_ars") or bd.get("total_usd"):
        lines.append(f"TOTAL: {_fmt(bd.get('total_ars'))} ARS / {_fmt(bd.get('total_usd'))} USD")
    for key, label in (("mo_items", "MANO DE OBRA"), ("sectors", "SECTORES")):
        val = bd.get(key)
        if isinstance(val, list) and val:
            lines.append(f"{label}: " + "; ".join(str(x)[:160] for x in val[:20]))
    if brief:
        lines.append("PEDIDO ORIGINAL DEL OPERADOR:\n" + brief.strip()[:3000])
    return "\n".join(lines)
