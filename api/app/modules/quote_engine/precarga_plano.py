"""Lo que ya está ESCRITO en el plano (o en el pedido) se carga solo en el Paso 2; no se vuelve a preguntar.

Funciones puras, sin modelo. Solo se aceptan formas claras: ante cualquier duda (negación rara, «por cuenta del
cliente», otro material, una medida que no se entiende) no se carga nada y se pregunta como siempre. Lo que escribió
el operador manda sobre el plano. El borde se pregunta siempre.
"""
from __future__ import annotations

import re
import unicodedata

from app.core import company_config
from app.modules.quote_engine.pedido import servicios_de
from app.modules.quote_engine.context_requirements import (
    ambientes_del_quote, ambientes_en_linea, anafe_por_ambiente, aplicar_servicios_por_ambiente,
    ORIGEN_ZOCALO_PASO2, quitar_zocalo_trasero,
)

_FRASES = re.compile(r"(?<!\d)\.|\.(?!\d)|[;\n|·]")
_COMAS = re.compile(r"(?<!\d),|,(?!\d)")
_DUDA = re.compile(r"a confirmar|a definir|consultar|opcional|\?|segun|puede ser")
# Cualquiera de estas palabras en la frase = no se afirma nada (salvo las negaciones claras de abajo).
_NO_AFIRMA = re.compile(
    r"\b(no|sin|ni|tampoco|nada|existente|provist[oa]s?|cotiza\w*|ceramic\w*|porcelanato|mdf|melamina|madera|piso)\b"
    r"|\b(del|el) cliente\b|\bcliente (provee|trae|pone|coloca)|\bya (tiene|hay|esta)")
# «sin zócalo», «no lleva zócalo», «zócalo: no» — y nada después que lo acote (lateral, atrás, solo…).
_NEGADO = r"(?:\b(?:sin|no lleva) {0}s?\b|\b{0}s?\s*:\s*no(?: lleva)?\b)(?!\s*(?:lateral|trasero|atras|en\b|de\b|para\b|del\b))"
_ZOCALO, _PILETA = r"\bzocalos?\b", r"(?:pileta|bacha)"
_TIPOS = (
    ("De apoyo", r"\b(?:pileta|bacha|lavatorio|cuenco)s? (?:de |para )?apoyo\b"),
    ("Johnson", r"\b(?:pileta|bacha)s? (?:\w+ ){0,2}(?:johnson|luxor)\b"),
    ("Integrada", r"\b(?:pileta|bacha)s? integrada"),
    ("Empotrada", r"\b(?:pileta|bacha)s? (?:(?:es|va|sera|de \w+) )?(?:empotrada|bajo ?mesada|pegada)"),
)
_TEMAS = {"pileta": r"pileta|bacha|empotrad|apoyo|johnson|luxor|lavatorio", "zocalo": r"zocalo", "anafe": r"anafe"}


def _plano(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in n if unicodedata.category(c) != "Mn")


def _zocalo(frase: str) -> str | None:
    """«Sí, N cm» solo si todos los números de la frase se entienden como UN alto (o no hay y dice lleva/con)."""
    patron = r"(\d+(?:[.,]\d+)?) ?cm\b|\b(0[.,]\d+)(?: ?m\b|\b)"
    altos = {round(float(cm.replace(",", ".")) if cm else float(m.replace(",", ".")) * 100)
             for cm, m in re.findall(patron, frase)}
    if re.search(r"\d", re.sub(patron, " ", frase)):
        return None  # hay un número que no se entiende («70 mm», «h=7»)
    if not altos:
        if not re.search(r"\b(lleva|con)\b[^,]*zocalo", frase):
            return None
        altos = {round(float(company_config.get("measurements.default_zocalo_height", 0.05) or 0.05) * 100)}
    return f"Sí, {altos.pop()} cm" if len(altos) == 1 and 0 < next(iter(altos)) <= 30 else None


def leer_texto(texto: str, partir_comas: bool = False) -> list[tuple[str, str, str]]:
    """[(servicio, valor, frase)] de lo que el texto afirma sin dudas."""
    out: list[tuple[str, str, str]] = []
    frases = _FRASES.split(_plano(texto))
    if partir_comas:
        frases = [p for f in frases for p in _COMAS.split(f)]
    for frase in (f.strip() for f in frases):
        if not frase or _DUDA.search(frase):
            continue
        afirma = not _NO_AFIRMA.search(frase)
        if re.search(_ZOCALO, frase):
            if re.search(_NEGADO.format("zocalo"), frase):
                out.append(("zocalo", "No lleva", frase))
            elif afirma and (v := _zocalo(frase)):
                out.append(("zocalo", v, frase))
        if re.search(_NEGADO.format(_PILETA), frase):
            out.append(("pileta", "No lleva", frase))
        elif afirma:
            tipos = [v for v, rx in _TIPOS if re.search(rx, frase)]
            if len(tipos) == 1:
                out.append(("pileta", tipos[0], frase))
        if re.search(r"\banafes?\b", frase):
            if re.search(_NEGADO.format("anafe"), frase):
                out.append(("anafe", "No", frase))
            elif afirma:
                out.append(("anafe", "Sí", frase))
    return out


def _del_texto(texto: str, amb: dict, unico: bool) -> dict[str, tuple[str, str]]:
    """{servicio: (valor, frase)} para un ambiente. Dos valores distintos = se pregunta.

    Una frase que nombra OTRO ambiente no vale; con varios ambientes, además, tiene que nombrar este."""
    vistos: dict[str, set] = {}
    for srv, valor, frase in leer_texto(texto, partir_comas=not unico):
        nombrados = {c for c, _ in ambientes_en_linea(frase)}
        if nombrados == {amb["clave"]} or (unico and not nombrados):
            vistos.setdefault(srv, set()).add((valor, frase))
    return {srv: sorted(v)[0] for srv, v in vistos.items() if len({x[0] for x in v}) == 1}


def _dibujados(bd: dict, sector_ids: list) -> set[int]:
    return {
        round(float(z.get("alto_m") or 0) * 100)
        for s in ((bd.get("dual_read_result") or {}).get("sectores")) or [] if s.get("id") in sector_ids
        for t in s.get("tramos") or [] for z in t.get("zocalos") or []
        if isinstance(z, dict) and z.get("ml") != 0 and z.get("origen") != ORIGEN_ZOCALO_PASO2
    }


def precargar(bd: dict, cols: dict, pedidos: list[str]) -> None:
    """Completa `servicios_por_ambiente` con lo escrito y anota el origen en `bd["servicios_origen"]`. Modifica en el lugar.

    `pedidos` = lo que escribió el operador, del más viejo al más nuevo. No pisa lo que ya contestó en la pantalla;
    lo que se había leído de un plano anterior se vuelve a leer."""
    ambientes = ambientes_del_quote(bd)
    if not ambientes:
        return
    spa = {k: dict(v) for k, v in (bd.get("servicios_por_ambiente") or {}).items()}
    retirados: set[str] = set()
    for clave, o in (bd.pop("servicios_origen", None) or {}).items():
        sub, _, srv = clave.rpartition(".")
        if (spa.get(sub) or {}).get(srv) == o.get("valor"):
            del spa[sub][srv]
            retirados.add(srv)
    dual = bd.get("dual_read_result") or {}
    notas = "\n".join(str(n) for n in dual.get("notas_texto_plano") or dual.get("notas_del_plano") or [])
    origen: dict = {}
    for amb in ambientes:
        unico = len(ambientes) == 1
        del_plano = _del_texto(notas, amb, unico)
        por_texto = [_del_texto(t, amb, unico) for t in pedidos]
        for srv in servicios_de(amb["clave"], amb["servicios"]):
            if srv == "borde" or (spa.get(amb["clave"]) or {}).get(srv) not in (None, ""):
                continue
            dicho = [d[srv] for d in por_texto if srv in d]
            if dicho:
                de, (valor, frase) = "pedido", dicho[-1]
            elif srv in del_plano and not any(re.search(_TEMAS[srv], _plano(t)) for t in pedidos):
                de, (valor, frase) = "plano", del_plano[srv]
            else:
                continue  # el operador lo nombró de una forma que no se entiende: se pregunta
            aviso = None
            if srv == "zocalo":
                altos = _dibujados(bd, amb["sector_ids"])
                if altos and valor == "No lleva":
                    continue  # el dibujo dice lo contrario: se pregunta
                if altos and altos != {int(re.search(r"\d+", valor).group())}:
                    aviso = "El despiece tiene zócalos dibujados con otro alto: revisalos."
                elif "lateral" in frase:
                    aviso = "El plano también pide zócalo en los laterales: revisalo en el despiece."
            if srv == "pileta" and valor == "De apoyo" and amb["clave"] == "cocina":
                aviso = "En cocina la regla es pileta empotrada, pero dice de apoyo: revisalo."
            spa.setdefault(amb["clave"], {})[srv] = (valor == "Sí") if srv == "anafe" else valor
            origen[f"{amb['clave']}.{srv}"] = {"valor": spa[amb["clave"]][srv], "de": de, **({"aviso": aviso} if aviso else {})}
    if not origen and not retirados:
        return
    # Lo leído de un plano anterior que ya no está: se borra también lo que dejó para el cálculo.
    if "pileta" in retirados and not any(r.get("pileta") for r in spa.values()):
        bd.pop("pileta", None)
        bd.pop("pileta_qty_cero", None)
        cols["pileta"] = None
    if "zocalo" in retirados and not any(r.get("zocalo") for r in spa.values()):
        bd.pop("zocalo", None)
        quitar_zocalo_trasero(bd)
    if "anafe" in retirados and not any("anafe" in r for r in spa.values()):
        bd.pop("anafe", None)
        cols["anafe"] = False
    con_anafe = [a for a in ambientes if "anafe" in a["servicios"]]
    todos = all((spa.get(a["clave"]) or {}).get("anafe") is not None for a in con_anafe)
    aplicar_servicios_por_ambiente(bd, cols, spa, ambientes, anafe_por_amb=todos and anafe_por_ambiente(ambientes))
    if origen:
        bd["servicios_origen"] = origen
