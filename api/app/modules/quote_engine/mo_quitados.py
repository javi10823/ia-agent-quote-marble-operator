"""Renglones de mano de obra que el operador sacó a mano (`patch_quote_mo`).

Quedan en `quote_breakdown.mo_excluidos` y `calculate_quote` no los vuelve a generar: ni el recálculo por chat,
ni el panel de opciones, ni «recotizar con otro material». Vuelven solo si el operador los pide de nuevo.
Funciones puras.
"""
from __future__ import annotations

import re
import unicodedata


def _norm(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def clave_mo(descripcion) -> str:
    """Identifica un renglón. El flete cambia de nombre con la localidad: es uno solo."""
    d = _norm(descripcion).strip()
    return "flete" if d.startswith("flete") else d


_ALIAS = {"faldon": ("frentin", "buna", "corte 45"), "inglete": ("corte 45",)}


def coincide(palabra: str, descripcion) -> bool:
    """¿El «sacá X» del operador alcanza a este renglón? Sin acentos, con alias (faldón, inglete)."""
    p, d = _norm(palabra).strip(), clave_mo(descripcion)
    if not p or (d == "flete" and p.startswith("toma")):  # «Flete + toma medidas» no es una toma
        return False
    if p == "tomas":
        p = "toma"
    return any(x in d or x in _norm(descripcion) for x in _ALIAS.get(p, (p,)))


_PEDIDO = (  # (parte de la clave, cómo lo nombra el operador)
    ("flete", r"flete|viaje"),
    ("colocacion", r"coloca|instala"),
    ("anafe", r"anafe"),
    ("pileta", r"pileta|bacha"),
    ("frentin", r"frent|fald"),
    ("corte 45", r"corte ?45|inglete|fald"),
    ("buna", r"buna"),
    ("pulido", r"pulid"),
    ("regrueso", r"regrueso"),
    ("toma corriente", r"toma(?!s? (?:de )?medida)|enchufe"),
)
_AGREGAR = re.compile(r"\b(?:agreg|sum|pon|inclu|volv|repon|con\b|lleva|va\b|van\b|sean|son\b|quiero|cobr)")
_NEGAR = re.compile(r"\b(?:sin\b|no\b|sac|quit|elimin|borr|remov)")


def pedido_de_nuevo(mensaje: str, clave: str) -> bool:
    """True si el mensaje pide explícitamente volver a poner ese renglón."""
    patron = next((p for parte, p in _PEDIDO if parte in clave), None)
    if not patron:
        return False
    return any(
        re.search(patron, c) and _AGREGAR.search(c) and not _NEGAR.search(c)
        for c in re.split(r"[.;,\n]| pero ", _norm(mensaje))
    )
