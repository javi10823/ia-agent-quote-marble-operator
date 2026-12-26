"""Negaciones explícitas del operador sobre servicios («no cobres anafe», «sin pulido»).

Función pura y acotada: solo mira mensajes del operador (no los `[...]` del sistema), corta en
cláusulas, y por servicio gana la última mención. Ante una duda (preguntas, «no sé si», «no te
olvides de…») se abstiene. Sirve para forzar a False los flags que el modelo manda de más y para
que el respaldo por palabra suelta de pileta no tome una mención negada como un pedido.
"""
from __future__ import annotations

import re
import unicodedata

_OBJETOS = {
    "anafe": re.compile(r"\b(?:anafe|anafes|hornalla|hornallas)\b"),
    "pulido": re.compile(r"\bpulid[oa]s?\b"),
    "pileta": re.compile(r"\b(?:pileta|piletas|bacha|bachas)\b"),
}
_CORTE = re.compile(r"[.;\n?!¿¡]|\b(?:pero|aunque)\b|\b(?:y|e)\s+(?:si|con)\b")
_DUDA = re.compile(
    r"\bno\s+(?:te\s+)?(?:olvid\w*|dej\w+\s+de)\b|\bno\s+s[eé]\b|\bno\s+hay\s+(?:problema|drama)\b"
    r"|\bno\s+es\s+que\b|\bno\s+import\w*\b|\bsi\s+(?:lleva|tiene)\b|\bcu[aá]nto\b|\bpor\s+qu[eé]\b"
)
_NEGA = re.compile(
    r"^(?:(?:y|ah|ok|dale|bueno|entonces|ojo)\W+)*"
    r"(?:no\s+(?:me\s+)?(?:cobr\w*|incluy\w*|llev\w*|va\b|vas\b|pong\w*|agreg\w*|hag\w*|corresponde\w*|aplic\w*)"
    r"|sin\b|sac\w+|quit\w+|nada\s+de|ning[uú]n\w*)"
)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def negaciones(textos: list[str]) -> dict[str, bool]:
    """{servicio: True} si la última mención explícita del operador lo niega.
    Un servicio afirmado después de la negación no aparece (gana lo último)."""
    estado: dict[str, bool] = {}
    for t in textos:
        if not isinstance(t, str) or t.lstrip().startswith("["):
            continue
        for cl in _CORTE.split(_norm(t)):
            cl = (cl or "").strip(" ,:-")
            if not cl or _DUDA.search(cl):
                continue
            cl = re.sub(r"^no\s*,\s*", "", cl)  # «no, cobrá el pulido»: respuesta, no negación
            negada = bool(_NEGA.match(cl))
            for clave, rx in _OBJETOS.items():
                if rx.search(cl):
                    estado[clave] = negada
    return {k: True for k, v in estado.items() if v}


def aplicar_negaciones(inputs: dict, textos: list[str]) -> list[str]:
    """Fuerza a False lo negado. Devuelve los cambios hechos (para el log)."""
    neg = negaciones(textos)
    cambios: list[str] = []
    if neg.get("anafe") and inputs.get("anafe"):
        inputs["anafe"] = False
        cambios.append("anafe")
    if neg.get("pulido"):
        for k in ("pulido", "pulido_ml"):
            if inputs.get(k):
                inputs[k] = False if k == "pulido" else 0
                cambios.append(k)
    return cambios


def pileta_negada(textos: list[str]) -> bool:
    return bool(negaciones(textos).get("pileta"))


def ml_declarado(textos: list[str], valor: float) -> bool:
    """El `pulido_ml` solo vale si el operador escribió ese número en una cláusula con «pulido»."""
    for t in textos:
        if not isinstance(t, str) or t.lstrip().startswith("["):
            continue
        for cl in _CORTE.split(_norm(t)):
            if _OBJETOS["pulido"].search(cl or ""):
                for n in re.findall(r"\d+(?:[.,]\d+)?", cl):
                    try:
                        if abs(float(n.replace(",", ".")) - float(valor)) < 0.006:
                            return True
                    except ValueError:
                        pass
    return False


def simular_negaciones(inputs: dict, textos: list[str]) -> list[str]:
    """Modo sombra: devuelve qué cambiaría `aplicar_negaciones` SIN tocar `inputs`."""
    return aplicar_negaciones(dict(inputs), textos)
