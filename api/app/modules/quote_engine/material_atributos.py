"""Color y textura de cada material del catálogo, y búsqueda por esos atributos.

El operador pide «liso blanco» o «negro veteado»: no hay un nombre que buscar. La tabla
`catalog/material-atributos.json` (una fila por material: color, textura, origen) permite
proponer los materiales que calzan para que elija uno; nunca se adivina en silencio.

Las palabras que se reconocen salen de `config.material_vocabulario` (editable); la tabla se
genera con `scripts/generar_atributos_materiales.py` deduciendo del NOMBRE y queda marcada
«inferido del nombre» hasta que alguien la revise. Un material de nombre de fantasía
(«Silestone Kensho») queda sin textura: no se inventa.
"""
from __future__ import annotations

import re
import unicodedata
from itertools import zip_longest

_VOCAB_RESPALDO: dict = {
    "colores": {
        "blanco": ["blanco", "blanca", "blancos", "blancas", "bianco", "white"],
        "negro": ["negro", "negra", "negros", "negras", "nero", "black"],
        "gris": ["gris", "grises", "grey", "gray", "grigio"],
        "beige": ["beige", "crema", "cream"],
        "marron": ["marron", "brown"],
        "verde": ["verde", "green"],
        "azul": ["azul", "blue"],
    },
    "texturas": {
        "liso": ["liso", "lisa", "lisos", "lisas"],
        "veteado": ["veteado", "veteada", "veta", "vetas", "marmolado"],
        "granulado": ["granulado", "moteado", "puntitos", "brillitos"],
    },
    "descripcion": {
        "colores": {"blanco": ["blanco", "blancos", "white"], "negro": ["negro", "negros", "black"],
                    "gris": ["gris", "grises", "grey"], "beige": ["beige", "crema"]},
        "texturas": {"liso": ["liso", "lisa", "lisos", "lisas"], "veteado": ["veteado", "veta"],
                     "granulado": ["granulado", "moteado"]},
        "ignorar": ["dos", "tres", "uno", "otro", "cuarzo", "color", "tipo"],
    },
    "familias_granulado": ["granito"],
    "familias_lisas_si_nombre_simple": ["silestone", "purastone", "puraprima", "neolith", "dekton", "laminatto"],
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"pura\s*stone", "purastone", s)
    s = re.sub(r"pura\s*prima|pra\s*prima", "puraprima", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def vocabulario() -> dict:
    from app.core import company_config

    v = company_config.get("material_vocabulario", None)
    return v if isinstance(v, dict) and v.get("colores") and v.get("texturas") else _VOCAB_RESPALDO


def _frases(lista) -> list[str]:
    return [_norm(x) for x in lista if _norm(x)]


def _contiene(texto_norm: str, frase: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(frase)}(?![a-z0-9])", texto_norm))


def _primero(texto_norm: str, grupos: dict) -> str | None:
    """Primer grupo (en el orden de la config) con alguna palabra presente."""
    for clave, palabras in grupos.items():
        if clave.startswith("_"):
            continue
        if any(_contiene(texto_norm, f) for f in _frases(palabras)):
            return clave
    return None


def color_de(texto: str, vocab: dict | None = None) -> str | None:
    v = vocab or vocabulario()
    return _primero(_norm(texto), v["colores"])


def deducir(nombre: str, familia: str, vocab: dict | None = None) -> dict:
    """{color, textura} deducidos del nombre. `None` = no se sabe (nunca se inventa)."""
    v = vocab or vocabulario()
    n = _norm(nombre)
    color = _primero(n, v["colores"])
    textura = _primero(n, {k: p for k, p in v["texturas"].items() if k != "liso"})  # veteado / granulado por nombre
    if textura is None:
        if familia in set(v.get("familias_granulado") or []):
            textura = "granulado"
        elif color and familia in set(v.get("familias_lisas_si_nombre_simple") or []):
            textura = "liso"
    return {"color": color, "textura": textura}


def tabla() -> dict[str, dict]:
    """{nombre normalizado → {nombre, color, textura, origen}} para los materiales VIGENTES del catálogo.

    La fila guardada en `material-atributos` (la que alguien revisó o corrigió) manda. Un material que
    todavía no tiene fila —recién importado— se deduce de su nombre en el momento, así entra a las búsquedas
    sin tener que regenerar nada. Una fila de un material que ya no está en el catálogo no se ofrece.
    """
    from app.modules.agent.tools.catalog_tool import _load_catalog
    from app.modules.quote_engine.material_resolver import _catalogo

    guardadas = {_norm(str(it.get("name") or "")): it for it in (_load_catalog("material-atributos") or [])}
    vocab = vocabulario()
    out: dict[str, dict] = {}
    for nombre, familia in _catalogo():
        k = _norm(nombre)
        fila = guardadas.get(k)
        if fila:
            out[k] = {"nombre": nombre, "color": fila.get("color"), "textura": fila.get("textura"),
                      "origen": fila.get("origen")}
        else:
            d = deducir(nombre, familia, vocab)
            out[k] = {"nombre": nombre, "color": d["color"], "textura": d["textura"],
                      "origen": "inferido del nombre (material nuevo)"}
    return out


def pide_atributos(texto: str) -> dict | None:
    """Si lo que escribió el operador es una DESCRIPCIÓN por color/textura («dos blancos lisos»), {color, textura}.

    Solo cuenta cuando TODAS sus palabras útiles son palabras de descripción (config `descripcion`): si trae un
    nombre propio («carrara», «norte», «ubatuba») es un material y se busca por nombre, no por atributo.
    """
    from app.modules.quote_engine.material_resolver import FAMILIAS, _RUIDO

    d = vocabulario().get("descripcion") or _VOCAB_RESPALDO["descripcion"]
    t = _norm(texto)
    familia = next((FAMILIAS[w] for w in t.split() if w in FAMILIAS), None)
    palabras = [w for w in t.split() if w not in _RUIDO and w not in FAMILIAS and not w.isdigit()]
    ignorar = {_norm(x) for x in d.get("ignorar", [])}
    colores = {k: {_norm(x) for x in v} for k, v in d["colores"].items() if not k.startswith("_")}
    texturas = {k: {_norm(x) for x in v} for k, v in d["texturas"].items() if not k.startswith("_")}
    color = tex = None
    for w in palabras:
        if w in ignorar:
            continue
        c = next((k for k, v in colores.items() if w in v), None)
        x = next((k for k, v in texturas.items() if w in v), None)
        if c and color is None:
            color = c
        elif x and tex is None:
            tex = x
        elif not c and not x:
            return None  # una palabra que no describe: es el nombre de un material
    if not color and not tex:
        return None
    return {"color": color, "textura": tex, "familia": familia}


def candidatos_por_atributos(texto: str, limite: int = 6) -> list[dict]:
    """Materiales del catálogo que calzan con el color y la textura pedidos, variando de familia.

    Si no hay ninguno con ambos, se ofrecen los del color pedido (la textura se relaja). Sin pedido → [].
    """
    pedido = pide_atributos(texto)
    if not pedido:
        return []
    tbl = tabla()
    if not tbl:
        return []
    filas = list(tbl.values())
    if pedido.get("familia"):
        # «granito blanco»: solo granitos (la familia que dijo el operador manda)
        from app.modules.quote_engine.material_resolver import _catalogo

        fam_de = {_norm(n): f for n, f in _catalogo()}
        filas = [f for f in filas if fam_de.get(_norm(f["nombre"])) == pedido["familia"]]
    exactos = [f for f in filas if (not pedido["color"] or f["color"] == pedido["color"])
               and (not pedido["textura"] or f["textura"] == pedido["textura"])]
    elegidos = exactos
    if not elegidos and pedido["color"]:
        elegidos = [f for f in filas if f["color"] == pedido["color"]]
    if not elegidos:
        return []
    # Una por familia a la vez para que las opciones sean variadas (no seis Silestone).
    por_familia: dict[str, list[dict]] = {}
    for f in sorted(elegidos, key=lambda x: x["nombre"]):
        por_familia.setdefault((_norm(f["nombre"]).split() or [""])[0], []).append(f)
    mezcla = [x for fila in zip_longest(*por_familia.values()) for x in fila if x]
    return [{"nombre": f["nombre"], "score": 0.5} for f in mezcla[:limite]]
