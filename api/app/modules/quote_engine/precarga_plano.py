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
    r"(?: (?:trasero|atras))?"
    rf"(?: ?:)?(?: {_ALTO})?(?: (?:en (?:el )?(?:fondo|atras)|trasero)(?P<lat> y (?:los )?laterales)?(?: contra (?:la )?pared)?)?")
_PIEZA = r"(?:(?:lleva|con) )?(?:la |una )?(?:pileta|bacha)(?: (?:es|va|sera))?(?: de)?"
_PILETAS = (
    ("De apoyo", rf"{_PIEZA} apoyo"),
    ("Johnson", rf"{_PIEZA} (?:(?:empotrada|simple|doble) )?(?:johnson|luxor)(?: (?:simple|doble|[a-z]*\d+\w*))?"),
    ("Integrada", rf"{_PIEZA} integrada"),
    ("Integrada recta", rf"{_PIEZA} integrada recta"),
    ("Integrada a 45", rf"{_PIEZA} integrada a 45(?: ?[°º]| grados)?"),
    ("Integrada desagüe oculto", rf"{_PIEZA} integrada (?:con |de )?desague oculto"),
    ("Empotrada", rf"{_PIEZA} (?:empotrada|bajo ?mesada|pegada)(?: (?:simple|doble))?"),
)
_ANAFE = re.compile(r"(?:(?:lleva|con) )?(?:el |un )?anafe(?: (?:a gas|electrico|de induccion|vitroceramico))?")
_NO = r"(?:sin|no lleva) {0}s?|{0}s?(?: ?:)? no(?: lleva)?"
# Otras formas de nombrar el anafe: con una de estas no se puede decir que no lleva.
_QUIZA_ANAFE = re.compile(r"anafe|hornall|quemador|induccion|vitroceram|cocina a gas")
# «Empotrada que trae el cliente» dice el tipo Y de quién es: lo segundo no lo vuelve dudoso. Solo detrás del tipo:
# «sin pileta, la trae el cliente» se sigue preguntando.
_DEL_CLIENTE = re.compile(r"\b(empotrada|apoyo) (?:que (?:la )?(?:trae|pone|provee) el cliente|del cliente)\b")
_MESADA = (r"(?:(?:la|una) )?(?:mesada|isla|barra)(?: de (?:la )?(?:cocina|bano|lavadero))?(?: de)?"
           r" \d+(?:[.,]\d+)? ?(?:x|por) ?\d+(?:[.,]\d+)?(?: ?(?:m|cm|mts?|metros))?(?: (?:en|de) [a-z0-9 ]+)?")


def _neutra(frase: str) -> bool:
    """Un pedazo que habla de otra cosa (la mesada y sus medidas, colocación, flete, la localidad) y por eso no
    vuelve dudoso al resto de la oración. Lista cerrada: cualquier otra cosa sigue anulándola."""
    if any(re.search(rx, frase) for rx in _TEMAS.values()):
        return False
    zonas = company_config.get("zone_aliases", {}) or {}
    lugares = [_plano(a) for a, z in zonas.items() if isinstance(z, dict)]
    lugares.append(_plano(company_config.localidad_por_defecto()))
    lugar = "|".join(re.escape(x) for x in lugares if x)
    return bool(re.fullmatch(
        rf"(?:(?:con|sin|lleva|no lleva) )?(?:colocacion|flete|envio)(?: (?:a|en) (?:{lugar}))?"
        rf"|(?:en )?(?:{lugar})|{_MESADA}", frase))


# Formas que solo valen dentro del recuadro de un ambiente.
_SIN_PILETA = re.compile(r"(?:sin|no lleva) (?:pileta|bacha)")
_MEDIDA = r"(?: \((?P<{0}>\d+[.,]\d+)\))?"
_ZOCALO_ZONA = re.compile(
    r"zocalos? ?: ?h ?= ?(?P<cm>\d{1,2}) ?cm en (?:el )?fondo" + _MEDIDA.format("f") +
    r"(?: y (?P<lados>lateral (?:izquierdo|derecho)|(?:ambos|los) laterales)" + _MEDIDA.format("l") + r")?")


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
        oracion = _DEL_CLIENTE.sub(r"\1", " ".join(oracion.split()))
        frases = [" ".join(f.split()) for f in _COMAS.split(oracion)]
        formas = [_forma(_sin_ambiente(f, ambientes_en_linea(f))) if f else None for f in frases]
        # La oración vale entera o nada: un pedazo que no se entiende («no incluye: grifería, pileta») la anula.
        dudosa = excluye or _DUDA.search(oracion) or any(f and not h and not _neutra(f) for f, h in zip(frases, formas))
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


def _lineas_de(amb: dict, textos: list) -> list[str]:
    """Los renglones que pueden hablar de este ambiente: los que lo nombran y los que no nombran ninguno."""
    out = []
    for renglon in (r for t in textos for r in str(t).split("\n")):
        nombrados = {c for c, _ in ambientes_en_linea(renglon)}
        if not nombrados or amb["clave"] in nombrados:
            out.append(renglon)
    return out


def _con_pileta(dual: dict, clave: str) -> bool:
    return any("(con pileta)" in str(t.get("descripcion") or "")
               for s in dual.get("sectores") or [] if s.get("tipo") == clave for t in s.get("tramos") or [])


def _de_recuadro(renglones: list[str], amb: dict) -> tuple[dict, re.Match | None]:
    """Lo que dicen los textos del recuadro de UN ambiente, y el renglón de zócalo con sus lados si lo hay."""
    llanos = [" ".join(_plano(r).split()) for r in renglones]
    zoc = [m for r in llanos if (m := _ZOCALO_ZONA.fullmatch(r))]
    sin_pileta = [r for r in llanos if _SIN_PILETA.fullmatch(r)]
    resto = [r for r in llanos if not _ZOCALO_ZONA.fullmatch(r) and r not in sin_pileta]
    dicho = _del_texto("\n".join(resto), amb, True)
    lados = None
    if len(zoc) == 1 and "zocalo" not in dicho and 1 <= int(zoc[0]["cm"]) <= 30:
        dicho["zocalo"], lados = (f"Sí, {int(zoc[0]['cm'])} cm", ""), zoc[0]
    elif zoc:
        dicho["zocalo"] = (None, "")
    if sin_pileta:
        dicho["pileta"] = ("No lleva", sin_pileta[0]) if "pileta" not in dicho else (None, "")
    return dicho, lados


def _completar_zocalos(bd: dict, sector_ids: list, m: re.Match) -> str | None:
    """Compara los lados escritos con los dibujados. Completa lo que falta en una pieza rectangular.

    Devuelve un aviso si no cierran; si cierran, marca el sector para que no se agreguen zócalos de más."""
    sectores = [s for s in ((bd.get("dual_read_result") or {}).get("sectores")) or [] if s.get("id") in sector_ids]
    if sectores and all(s.get("zocalos_del_plano") for s in sectores):
        return None  # ya verificados (si el operador los sacó, están guardados aparte: no se dibujan de nuevo)
    tramos = [t for s in sectores for t in s.get("tramos") or []]
    n_lat = 0 if not m["lados"] else 2 if m["lados"].endswith("laterales") else 1

    def _val(t: dict, k: str) -> float:
        return float((t.get(k) or {}).get("valor") or 0)

    num = lambda v: float(v.replace(",", ".")) if v else None  # noqa: E731
    rectangulo = len(tramos) == 1
    fondo = num(m["f"]) or (_val(tramos[0], "largo_m") if rectangulo else None)
    lateral = num(m["l"]) or (_val(tramos[0], "ancho_m") if rectangulo else None)
    aviso = "Revisá los zócalos en el despiece: no coinciden con los lados que dice el plano."
    if not fondo or (n_lat and not lateral):
        return aviso
    esperados = [("trasero", fondo)] + [("cabecera", lateral)] * n_lat
    alto = int(m["cm"]) / 100
    dibujados = [(t, z) for t in tramos for z in t.get("zocalos") or [] if z.get("tipo") != "alzada"]
    # Lado por lado: cuál de los dibujados es cada uno de los escritos (mismo largo; si hay dos, el del mismo lado).
    faltan, sobran = list(esperados), list(dibujados)
    for lado, ml in esperados:
        iguales = [p for p in sobran if abs(float(p[1].get("ml") or 0) - ml) <= 0.015]
        if iguales:
            sobran.remove(next((p for p in iguales if p[1].get("lado") == lado), iguales[0]))
            faltan.remove((lado, ml))
    total_ok = abs(sum(float(z.get("ml") or 0) for _, z in dibujados) - sum(ml for _, ml in esperados)) <= 0.015
    if (faltan or sobran) and (rectangulo or not faltan):
        # Lo que el renglón dice se pone; lo que no dice, no. No se toca si el sobrante tiene otro alto (puede ser de
        # otro renglón), si lo puso el operador o si hay alzada (su zócalo puede salir de una resta).
        if any(z.get("origen") not in (None, "IA_PLANO")
               or not (z.get("alto_por_defecto") or abs(float(z.get("alto_m") or 0) - alto) <= 0.005)
               or z.get("_manual") for _, z in sobran) or (
                   sobran and any(z.get("tipo") == "alzada" for t in tramos for z in t.get("zocalos") or [])):
            return aviso
        for t, z in sobran:
            t["zocalos"] = [x for x in t["zocalos"] if x is not z]
        _quitar_notas(sectores, sobran)
        if faltan:  # solo en una pieza rectangular: se sabe en qué pieza va
            t = tramos[0]
            qty = int(t.get("quantity") or 1)
            t.setdefault("zocalos", []).extend(
                {"tipo": "zocalo", "lado": lado, "ml": round(ml, 2), "alto_m": alto, "m2": round(ml * alto * qty, 2),
                 "quantity": qty, "status": "CONFIRMADO", "opus_ml": None, "sonnet_ml": None} for lado, ml in faltan)
    elif not total_ok:
        return aviso
    _confirmar_escritos(tramos, [num(m["f"])] + [num(m["l"])] * n_lat, int(m["cm"]) / 100)
    for s in sectores:
        s["zocalos_del_plano"] = True
    return None


def _quitar_notas(sectores: list, sacados: list) -> None:
    """El aviso suelto del lector sobre un zócalo que se sacó tampoco va."""
    for t, z in sacados:
        nota = (f"{t.get('descripcion')}: {z.get('tipo')} {float(z.get('ml') or 0):.2f} × "
                f"{float(z.get('alto_m') or 0):.2f} m leído del plano")
        for s in sectores:
            avisos = s.get("ambiguedades") or []
            donde = next((i for i, a in enumerate(avisos) if (a.get("texto") if isinstance(a, dict) else a) == nota), None)
            if donde is not None:
                del avisos[donde]  # uno solo: si queda otro igual, es de la fila que se dejó


def _confirmar_escritos(tramos: list[dict], escritos: list, alto: float) -> None:
    """Un zócalo leído cuyo largo (entre paréntesis) y alto dice el renglón del plano no queda «por confirmar».

    Ante la duda no se toca: más piezas de un largo que lados escritos con ese largo, o un tramo con alzada (su zócalo
    puede salir de una resta)."""
    escritos = [e for e in escritos if e]
    dibujados = [(t, z) for t in tramos for z in t.get("zocalos") or [] if z.get("tipo") != "alzada"]

    def _igual(a, b) -> bool:
        return abs(float(a or 0) - b) <= 0.015

    for t, z in dibujados:
        # El alto se compara justo (0,5 cm): 6 cm no confirma un renglón que dice 7.
        if z.get("status") != "UNANCHORED" or abs(float(z.get("alto_m") or 0) - alto) > 0.005:
            continue
        if any(x.get("tipo") == "alzada" for x in t["zocalos"]):
            continue
        lados = sum(_igual(z.get("ml"), e) for e in escritos)
        if lados and sum(_igual(x.get("ml"), float(z["ml"])) for _, x in dibujados) <= lados:
            z["status"] = "CONFIRMADO"
            z.pop("unanchored_reason", None)
            z.pop("alto_por_defecto", None)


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
    recuadros = dual.get("textos_por_ambiente") or {}
    marcados = False
    for amb in ambientes:
        unico = len(ambientes) == 1
        lados = None
        if amb["clave"] in recuadros:  # se lee solo su recuadro, como si fuera el único
            del_plano, lados = _de_recuadro(recuadros[amb["clave"]], amb)
        else:
            del_plano = _del_texto(notas, amb, unico)
        por_texto = [_del_texto(t, amb, unico) for t in pedidos]
        # Sin anafe escrito (ni con otro nombre) ni dibujado: no lleva, no se pregunta.
        if (amb["clave"] in recuadros and "anafe" not in del_plano
                and amb["clave"] not in (dual.get("sin_recuadro") or [])
                and not any(_QUIZA_ANAFE.search(_plano(t)) for t in [*recuadros[amb["clave"]], *_lineas_de(amb, pedidos)])
                and (dual.get("circulos_por_ambiente") or {}).get(amb["clave"], 0) < 2):
            # Una nota fuera de los recuadros que habla de anafe sin decir dónde es de la cocina; si nombra este
            # ambiente, es suya.
            sueltas = [t for t in _lineas_de(amb, dual.get("textos_generales") or []) if _QUIZA_ANAFE.search(_plano(t))]
            nombrado = any(ambientes_en_linea(t) for t in sueltas)  # `_lineas_de` ya sacó las que son de otro
            if not sueltas or (not nombrado and amb["clave"] != "cocina" and any(a["clave"] == "cocina" for a in ambientes)):
                del_plano = {**del_plano, "anafe": ("No", "")}
            elif dicho_suelto := _del_texto("\n".join(sueltas), amb, True).get("anafe"):
                del_plano = {**del_plano, "anafe": dicho_suelto}
        if vecinos := (dual.get("comparten_recuadro") or {}).get(amb["clave"]):
            # Su recuadro también dibuja otro ambiente: no se sabe de quién es el anafe, ni la pileta si la
            # pieza que la lleva es del otro. Se pregunta, para no cobrarla dos veces.
            ajena = not _con_pileta(dual, amb["clave"]) and any(_con_pileta(dual, v) for v in vecinos)
            del_plano = {k: v for k, v in del_plano.items() if k != "anafe" and not (k == "pileta" and ajena)}
        for srv in servicios_de(amb["clave"], amb["servicios"]):
            if srv == "zocalo" and lados and (spa.get(amb["clave"]) or {}).get(srv) not in (None, ""):
                # ya contestado: igual se verifican los lados del plano, para que la respuesta mande sobre ellos
                _completar_zocalos(bd, amb["sector_ids"], lados)
                marcados = True
            if srv == "borde" or (spa.get(amb["clave"]) or {}).get(srv) not in (None, ""):
                continue
            dicho = [d[srv] for d in por_texto if srv in d]  # lo ÚLTIMO que dijo el operador manda sobre el plano
            de, (valor, frase) = ("pedido", dicho[-1]) if dicho else ("plano", del_plano.get(srv, (None, "")))
            if valor is None:
                continue  # no está escrito, o está dicho de una forma que no se entiende: se pregunta
            aviso = None
            if srv == "zocalo":
                completar = _completar_zocalos(bd, amb["sector_ids"], lados) if de == "plano" and lados else False
                altos = _dibujados(bd, amb["sector_ids"])
                if altos and valor == "No lleva":
                    continue  # el dibujo dice lo contrario: se pregunta
                if altos and altos != {int(re.search(r"\d+", valor).group())}:
                    aviso = "El despiece tiene zócalos dibujados con otro alto: revisalos."
                elif completar:
                    aviso = completar
                elif "lateral" in frase:
                    aviso = "El plano también pide zócalo en los laterales: revisalo en el despiece."
            if srv == "pileta" and valor == "De apoyo" and amb["clave"] == "cocina":
                aviso = "En cocina la regla es pileta empotrada, pero dice de apoyo: revisalo."
            spa.setdefault(amb["clave"], {})[srv] = (valor == "Sí") if srv == "anafe" else valor
            origen[f"{amb['clave']}.{srv}"] = {"valor": spa[amb["clave"]][srv], "de": de, **({"aviso": aviso} if aviso else {})}
    if not origen and not retirados and not marcados:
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
