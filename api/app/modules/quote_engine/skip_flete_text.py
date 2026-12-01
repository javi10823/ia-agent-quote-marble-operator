"""¿El operador dijo que el presupuesto va SIN flete? Decisión por texto, en código.

Antes bastaba con que apareciera «retiro en» en cualquier parte del pedido: «Con flete a Funes; retiro en
obra de la mesada vieja» salía sin flete (revisión Opus 01/12). Ahora:
- una frase explícita («sin flete», «sacar el flete»…) siempre vale;
- una frase de «el cliente retira» solo vale si el pedido no pide flete en otra parte.
"""
import re

_EXPLICITAS = (
    "sin flete", "no necesita flete", "sin el flete",
    "sacar flete", "quitar flete", "remover flete", "eliminar flete",
    "sacar el flete", "quitar el flete", "ya no lleva flete",
)
_RETIRA_EL_CLIENTE = (
    "lo retiro", "retiro yo", "voy a buscar", "lo busco",
    "retira en fábrica", "retira en fabrica",
    "retiro en fábrica", "retiro en fabrica", "retiro en taller", "retiro en el taller",
    "retiro en la fábrica", "retiro en la fabrica", "retiro en marmolería", "retiro en marmoleria",
)
# «con flete», «flete a Funes», «colocación y flete», «incluye flete»… (no «sin flete»).
_PIDE_FLETE = re.compile(r"(?<!sin )(?<!sin el )(?<!sacar )(?<!quitar )\bflete\b")


def should_skip_flete(text: str) -> bool:
    t = (text or "").lower()
    if any(p in t for p in _EXPLICITAS):
        return True
    if any(p in t for p in _RETIRA_EL_CLIENTE):
        return not _PIDE_FLETE.search(t)
    return False
