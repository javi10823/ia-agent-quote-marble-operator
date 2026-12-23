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

_ORACIONES = re.compile(r"(?<!\d)\.|\.(?!\d)|[;\n|·]")
_COMAS = re.compile(r"(?<!\d),|,(?!\d)")
# En la misma oración, esto cambia lo que se dice («sin pileta, la trae el cliente»): no se carga nada de ella.
_DUDA = re.compile(r"\?|\b(o|pero|salvo|excepto|menos|segun|consultar|opcional|puede)\b|a confirmar|a definir"
                   r"|\b(del|el) cliente\b|\bcliente (provee|trae|pone|coloca)")
# En cualquier parte del texto, esto puede alcanzar a los renglones de abajo («No incluye:»): no se carga nada.
_EXCLUYE = re.compile(r"no (se )?inclu|no comprende|\b(excluy\w*|retirar|sacar|quitar|eliminar|anular|cambiar|provist\w*|terceros)\b|:[ \t]*$", re.M)
_TEMAS = {"pileta": r"pileta|bacha|empotrad|apoyo|johnson|luxor|lavatorio|cuenco", "zocalo": r"zocalo", "anafe": r"anafe"}
# Formas CERRADAS: la frase entera tiene que ser una de estas. Una palabra de más = se pregunta.
_ALTO = r"(?:de )?(?:h ?)?(?:(?P<cm>\d{1,2}) ?cm|(?P<m>0[.,]\d\d?)(?: ?m)?)(?: de alto)?"
_ZOCALO = re.compile(
    r"(?P<lleva>(?:lleva |con ))?zocalos?(?: de (?:granito|marmol|silestone|dekton|neolith|purastone|el mismo material))?"
    rf"(?: ?:)?(?: {_ALTO})?(?: (?:en (?:el )?(?:fondo|atras)|trasero)(?P<lat> y (?:los )?laterales)?(?: contra (?:la )?pared)?)?")
_PIEZA = r"(?:(?:lleva|con) )?(?:la |una )?(?:pileta|bacha)(?: (?:es|va|sera))?(?: de)?"
_PILETAS = (
    ("De apoyo", rf"{_PIEZA} apoyo"),
    ("Johnson", rf"{_PIEZA} (?:(?:empotrada|simple|doble) )?(?:johnson|luxor)(?: (?:simple|doble|[a-z]*\d+\w*))?"),
    ("Integrada", rf"{_PIEZA} integrada"),
    ("Empotrada", rf"{_PIEZA} (?:empotrada|bajo ?mesada|pegada)(?: (?:simple|doble))?"),
)
_ANAFE = re.compile(r"(?:(?:lleva|con) )?(?:el |un )?anafe(?: (?:a gas|electrico|de induccion|vitroceramico))?")
_NO = r"(?:sin|no lleva) {0}s?|{0}s?(?: ?:)? no(?: lleva)?"


def _plano(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in n if unicodedata.category(c) != "Mn")


def _forma(frase: str) -> tuple[str, str] | None:
    """(servicio, valor) si la frase entera es una forma conocida."""
    if re.fullmatch(_NO.format("zocalo"), frase):
        return "zocalo", "No lleva"
    if m := _ZOCALO.fullmatch(frase):
        if m["cm"] or m["m"]:
            alto = float(m["cm"]) if m["cm"] else float(m["m"].replace(",", ".")) * 100
        elif m["lleva"]:
            alto = float(company_config.get("measurements.default_zocalo_height", 0.05) or 0.05) * 100
        else:
            return None
        return ("zocalo", f"Sí, {round(alto)} cm") if 1 <= alto <= 30 and abs(alto - round(alto)) < 0.01 else None
    for valor, rx in _PILETAS:
        if re.fullmatch(rx, frase):
            return "pileta", valor
    if re.fullmatch(_NO.format("anafe"), frase):
        return "anafe", "No"
    if _ANAFE.fullmatch(frase):
        return "anafe", "Sí"
    return None


def _sin_ambiente(frase: str, nombrados: list[tuple[str, str]]) -> str:
    """«cocina: pileta johnson» / «en el baño sin zócalo» → sin el nombre del ambiente adelante."""
    for _, palabra in nombrados:
        frase = re.sub(rf"^(?:en )?(?:(?:la|el) )?{re.escape(_plano(palabra))}\b\s*[:\-]?\s*", "", frase)
    return frase


def leer_texto(texto: str) -> list[tuple[str, str | None, str, set[str]]]:
    """[(servicio, valor o None si lo nombra sin que se entienda, frase, ambientes que nombra)]."""
    out: list[tuple[str, str | None, str, set[str]]] = []
    excluye = _EXCLUYE.search(_plano(texto))
    for oracion in _ORACIONES.split(_plano(texto)):
        frases = [" ".join(f.split()) for f in _COMAS.split(oracion)]
        formas = [_forma(_sin_ambiente(f, ambientes_en_linea(f))) if f else None for f in frases]
        # La oración vale entera o nada: un pedazo que no se entiende («no incluye: grifería, pileta») la anula.
        dudosa = excluye or _DUDA.search(oracion) or any(f and not h for f, h in zip(frases, formas))
        for frase, forma in zip(frases, formas):
            temas = [t for t, rx in _TEMAS.items() if re.search(rx, frase)]
            if not temas:
                continue
            nombres = ambientes_en_linea(frase)
            ambientes = {c for c, _ in nombres}
            hallado = None if dudosa else forma
            out.extend((t, hallado[1] if hallado and hallado[0] == t else None, frase, ambientes) for t in temas)
    return out


def _del_texto(texto: str, amb: dict, unico: bool) -> dict[str, tuple[str | None, str]]:
    """{servicio: (valor, frase)} para un ambiente; valor None = lo nombra y no se sabe qué dice.

    Una frase que nombra OTRO ambiente no vale. Con varios ambientes, una forma clara tiene que nombrar este."""
    vistos: dict[str, set] = {}
    # con un solo ambiente leído, si el texto habla además de otro no se sabe de cuál es cada renglón
    ajeno = unico and any(c != amb["clave"] for linea in texto.splitlines() for c, _ in ambientes_en_linea(linea))
    for srv, valor, frase, nombrados in leer_texto(texto):
        valor = None if ajeno else valor
        suyo = nombrados == {amb["clave"]} or (unico and not nombrados)
        if suyo or (valor is None and (not nombrados or amb["clave"] in nombrados)):
            vistos.setdefault(srv, set()).add((valor, frase))
    return {srv: (next(iter(v)) if len({x[0] for x in v}) == 1 else (None, "")) for srv, v in vistos.items()}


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
            dicho = [d[srv] for d in por_texto if srv in d]  # lo ÚLTIMO que dijo el operador manda sobre el plano
            de, (valor, frase) = ("pedido", dicho[-1]) if dicho else ("plano", del_plano.get(srv, (None, "")))
            if valor is None:
                continue  # no está escrito, o está dicho de una forma que no se entiende: se pregunta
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
