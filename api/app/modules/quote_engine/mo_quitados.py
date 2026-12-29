"""Renglones de mano de obra que el operador sacó: un recálculo no los vuelve a cobrar.

El recálculo arma la mano de obra de cero con lo que mande el modelo, las notas del plano o las piezas, así que lo
sacado volvía solo. Se guarda en `quote_breakdown.mo_quitados` = {renglón: firma} y se vuelve a sacar después de
cada cálculo, hasta que el operador lo pida de nuevo (en el chat o marcándolo en el formulario). Lo que queda
afuera se avisa siempre: nunca se cobra de menos sin que se vea. Funciones puras.
"""
from __future__ import annotations

import json
import re
import unicodedata

from app.modules.quote_engine.calculator import compute_mo_totals

CLAVE = "mo_quitados"


def _norm(texto: str) -> str:
    s = unicodedata.normalize("NFD", (texto or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").strip()


def renglon(item: dict) -> str:
    """Identidad del renglón. El flete cambia de nombre con la localidad: es siempre el mismo."""
    d = _norm(item.get("description") or "")
    return "flete" if d.startswith("flete") else d


def coincide(palabra: str, descripcion: str) -> bool:
    """¿`remove_items: [palabra]` saca este renglón? «Flete + toma medidas» no es una toma de corriente."""
    d, p = (descripcion or "").lower(), (palabra or "").lower()
    if d.startswith("flete"):
        return p in d and ("flete" in p or "medidas" in p)
    return p in d


# Cómo nombra el operador cada renglón (sobre texto sin acentos).
_NOMBRES = {
    "flete": r"\bfletes?\b",
    "coloca": r"\bcoloca\w*",
    "anafe": r"\b(?:anafes?|hornallas?)\b",
    "toma": r"\btomas?\b(?!\s+(?:de\s+)?medidas)",
    "pulido": r"\bpulid[oa]s?\b",
    "buna": r"\bbunas?\b",
    "corte 45": r"\b(?:corte\s+45|inglete|a\s*45)\b",
    "frentin": r"\b(?:frentin\w*|faldon\w*)",
    "pileta": r"\b(?:piletas?|bachas?)\b",
    "regrueso": r"\bregrueso\b",
}
# Solo vuelve si el MENSAJE ENTERO es la orden: verbo en imperativo + renglones y nada más («agregá el anafe», «poné el anafe
# y las tomas», «con flete»). Si trae cualquier otra cosa (queja, pregunta, aclaración, «…, no») no se interpreta: queda
# afuera y el presupuesto lo avisa, así que nunca se cobra de menos sin verse ni se cobra algo que no se pidió.
_VERBO = (
    r"(?:agrega(?:r|le|lo|la|me)?|pone(?:r|le|lo|la|me)?|suma(?:r|le|lo|la|me)?|inclui(?:r|le|lo|la|me)?"
    r"|cobra(?:r|le|lo|la)?|volve a (?:poner|agregar|sumar|incluir|cobrar)(?:le|lo|la)?|que sean)"
)
_RELLENO = r"(?:(?:el|la|los|las|un|una|unos|unas|[1-9]\d*|agujeros?(?: de)?|tambien|de nuevo|otra vez)\s+)*"
_COLA = (  # lo único que puede venir después de un renglón
    r"(?:\s+(?:x\s*[1-9]\d*|[1-9]\d*(?:[.,]\d+)?(?:\s*ml?)?|de corriente|de nuevo|otra vez|tambien|por favor|porfa|mas))*"
)
_LOCALIDAD = r"(?:\s+a (?!(?:0|confirmar|definir|cargo|cuenta|medias)\b)[a-z0-9]+(?: [a-z]+)?)?"  # «flete a Funes»
_ARRANQUE = r"(?:no\s*,\s*)?(?:(?:ok|dale|bueno|ahora|entonces|tambien|al final|ah|si|por favor)\b[\s,]*)*"  # «no» solo con coma
_DECLARA = r"(?:(?:es|va|lleva|el cliente(?: ahora)? quiere)\s+(?:con\s+)?|con\s+)"
_TODO = rf"{_ARRANQUE}(?:volve a (?:poner|agregar|sumar|incluir|cobrar)|(?:pone|agrega) de nuevo) todo(?: lo que (?:saque|sacamos|habia))?"


def _nombre_de(clave: str) -> str:
    return next((rx for k, rx in _NOMBRES.items() if k in clave), re.escape(clave))


def pedidos_de_nuevo(mensaje: str, claves) -> set[str]:
    """Cuáles de los renglones sacados pide de vuelta este mensaje."""
    if not mensaje or mensaje.lstrip().startswith("["):  # turnos automáticos del sistema
        return set()
    texto = _norm(mensaje).strip(" .!¡")
    if re.fullmatch(_TODO, texto):
        return set(claves)
    nombres = {c: _nombre_de(c) for c in claves}
    cualquiera = "|".join(f"(?:{rx})" for rx in (*_NOMBRES.values(), *nombres.values()))
    flete = _NOMBRES["flete"]
    item = rf"{_RELLENO}(?:{flete}{_COLA}{_LOCALIDAD}|(?:{cualquiera}){_COLA})"
    une = rf"(?:\s*,\s*|\s+(?:y|e)\s+)(?:{_VERBO}\s+)?"
    orden = rf"{_ARRANQUE}(?:{_VERBO}\s+|{_DECLARA}){item}(?:{une}{item})*(?:\s*,?\s*(?:por favor|porfa))?"
    if not re.fullmatch(orden, texto):
        return set()
    return {c for c, rx in nombres.items() if re.search(rx, texto)}


def firma(quote, bd: dict, clave: str) -> str:
    """Lo que el formulario dice hoy sobre ese renglón. Si cambia, el operador lo volvió a decidir."""
    campo = next((c for k, c in (("anafe", "anafe"), ("coloca", "colocacion"), ("pileta", "pileta")) if k in clave), None)
    if not campo:
        return ""
    por_ambiente = [
        v.get(campo) for _, v in sorted((bd.get("servicios_por_ambiente") or {}).items()) if isinstance(v, dict)
    ]
    return json.dumps([getattr(quote, campo, None), por_ambiente], sort_keys=True, default=str)


def vigentes(quote, bd: dict | None, pedidos=()) -> list[str]:
    """Renglones que siguen afuera: los que no se cobran hoy, no se pidieron y el formulario no cambió."""
    bd = bd or {}
    cobrados = {renglon(m) for m in bd.get("mo_items") or []}
    return [
        c for c, f in (bd.get(CLAVE) or {}).items()
        if c not in cobrados and c not in pedidos and f == firma(quote, bd, c)
    ]


def apagar_opciones(bd: dict, sacados: list[str]) -> None:
    """Las opciones guardadas siguen a los renglones sacados."""
    quedan = " | ".join((m.get("description") or "").lower() for m in bd.get("mo_items") or [])
    quitado = " | ".join(sacados).lower()
    if "colocaci" in quitado:
        bd["colocacion"] = "colocaci" in quedan
    if "anafe" in quitado:
        bd["anafe"] = "anafe" in quedan
    if any(s.lower().startswith("flete") for s in sacados):
        bd["skip_flete"] = not any((m.get("description") or "").lower().startswith("flete") for m in bd.get("mo_items") or [])
        bd["flete_qty"] = None
    if "pulido de cantos x ml" in quitado:
        bd["pulido"], bd["pulido_ml"] = False, 0
    if "buña" in quitado:
        bd["buna"] = False
    if "corte 45" in quitado:
        bd["inglete"], bd["faldon_recto"] = False, True
    if "armado frentín" in quitado and "corte 45" not in quedan and "buña" not in quedan:
        bd["frentin"] = False


def volver_a_sacar(resultado: dict, claves) -> None:
    """Saca de un cálculo recién hecho los renglones `claves`, rehace los totales y avisa."""
    items = resultado.get("mo_items") or []
    fuera = [m["description"] for m in items if renglon(m) in claves]
    if not fuera:
        return
    resultado["mo_items"] = [m for m in items if renglon(m) not in claves]
    apagar_opciones(resultado, fuera)
    t = compute_mo_totals(
        resultado["mo_items"], resultado.get("sinks") or [], resultado.get("mo_discount_pct") or 0,
        resultado.get("material_currency", "ARS"), resultado.get("material_total") or 0,
        resultado.get("sobrante_total") or 0,
    )
    for k in ("mo_discount_amount", "total_mo_ars", "total_ars", "total_usd"):
        resultado[k] = t[k]
    resultado.setdefault("warnings", []).append(
        f"No volví a cobrar {', '.join(f'«{d}»' for d in fuera)} porque lo sacaste antes. Si va, pedilo de nuevo."
    )


def respetar(resultado: dict, quote, viejo_bd: dict | None, pedidos=()) -> None:
    """Aplica sobre `resultado` lo que el operador había sacado y deja la lista guardada."""
    claves = vigentes(quote, viejo_bd, pedidos)
    volver_a_sacar(resultado, claves)
    if claves:  # sin nada sacado el desglose queda igual que siempre
        resultado[CLAVE] = {c: viejo_bd[CLAVE][c] for c in claves}


def refirmar(quote, bd: dict) -> None:
    """Tras crear o actualizar columnas del presupuesto por código: ese cambio no es un pedido del operador."""
    if bd.get(CLAVE):
        bd[CLAVE] = {c: firma(quote, bd, c) for c in bd[CLAVE]}
