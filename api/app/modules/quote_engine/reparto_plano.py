"""Un plano con materiales por ambiente → un presupuesto por material, cada uno con SUS ambientes. Funciones puras.

Los materiales salen de los renglones de cada recuadro (`textos_por_ambiente`). Ante cualquier duda (un ambiente sin
material, uno que no está en el catálogo, el operador nombró material o pidió solo algunos ambientes) no se reparte:
queda un solo presupuesto y el material se pregunta.
"""
from __future__ import annotations

import copy
import re

from app.modules.quote_engine.context_requirements import (
    ambientes_del_quote, ambientes_en_linea, anafe_por_ambiente, aplicar_servicios_por_ambiente,
)
from app.modules.quote_engine.notas_servicios import decodificar_cid
from app.modules.quote_engine.precarga_rotulo import _FAMILIAS, _material_de, _plano

_ROTULADO = re.compile(r"(?:material(?: opcion(?: [a-z0-9]+)?| [a-z0-9])?|opcion(?: [a-z0-9]+)?) ?: ?(?P<v>.+)")
_LIMITA = re.compile(r"\b(solo|solamente|unicamente|no cotiz\w*)\b|\bsin (?:el |la )?(?:cocina|isla|bano|lavadero)\b")
AVISO = ("El plano trae materiales por ambiente pero no se pudieron repartir con seguridad: "
         "elegí el material de cada presupuesto.")


def mismo_material(a: str | None, b: str | None) -> bool:
    """Nombres de catálogo: «Blanco Zeus» y «Blanco Zeus Suede» son materiales distintos."""
    return " ".join(_plano(a or "").split()) == " ".join(_plano(b or "").split())


def materiales_de_zona(renglones: list[str]) -> tuple[list[str], bool]:
    """(materiales del recuadro, hay_dudas)."""
    out: list[str] = []
    duda = False
    for r in renglones or []:
        llano = " ".join(_plano(r).split())
        m = _ROTULADO.fullmatch(llano)
        if m:
            nombre = _material_de(m["v"])
        else:
            if not re.search(rf"\b(?:{_FAMILIAS})\b", llano) or "zocalo" in llano:
                continue
            nombre = _material_de(llano)
        if not nombre:
            duda = True
        elif not any(mismo_material(nombre, x) for x in out):
            out.append(nombre)
    return out, duda


def operador_decide(pedidos: list[str], claves: list[str]) -> bool:
    """El operador nombró un material o pidió solo una parte: manda lo suyo y no se reparte."""
    dichos = [t for t in pedidos if t and not t.startswith(("[", "(adjunt"))]
    llano = _plano("\n".join(dichos))
    if re.search(rf"\b(?:{_FAMILIAS})\b", llano) or _LIMITA.search(llano):
        return True
    nombrados = {c for linea in llano.splitlines() for c, _ in ambientes_en_linea(linea)}
    return bool(nombrados) and not set(claves) <= nombrados


def repartir(dual: dict, pedidos: list[str]) -> tuple[list[tuple[str, list[str]]], bool]:
    """([(material, [ambientes])] en orden de aparición, hay_que_avisar). Lista vacía = no se reparte."""
    ambientes = ambientes_del_quote({"dual_read_result": dual})
    claves = [a["clave"] for a in ambientes]
    textos = dual.get("textos_por_ambiente") or {}
    if len(claves) < 2 or not textos:
        return [], False
    leidos = {c: materiales_de_zona(textos.get(c) or []) for c in claves}
    if not any(m or d for m, d in leidos.values()):
        return [], False
    if operador_decide(pedidos, claves):
        return [], False
    if any(d or not m for m, d in leidos.values()) or any(a["clave"] == "_otro" for a in ambientes):
        # con un solo material en todo el plano no hay nada que repartir: no se avisa
        distintos = {" ".join(_plano(x).split()) for m, _d in leidos.values() for x in m}
        return [], len(distintos) + any(d for _m, d in leidos.values()) >= 2
    grupos: list[tuple[str, list[str]]] = []
    for c in claves:
        for mat in leidos[c][0]:
            grupo = next((g for g in grupos if mismo_material(g[0], mat)), None)
            if grupo:
                grupo[1].append(c)
            else:
                grupos.append((mat, [c]))
    return grupos, False


def _junto(texto: str) -> str:
    return re.sub(r"\W", "", _plano(decodificar_cid(str(texto))))


def notas_de_ambientes(dual: dict, claves: list[str]) -> list[str]:
    """Las notas del plano que valen para estos ambientes: lo escrito en sus recuadros y lo general.

    Una nota del recuadro de otro ambiente (o que nombra solo a otro) no puede cobrarse acá."""
    textos = dual.get("textos_por_ambiente") or {}
    propios = [r for c in claves for r in textos.get(c) or []]
    ajenos = [r for c, rs in textos.items() if c not in claves for r in rs]
    generales = list(dual.get("textos_generales") or [])

    def _vale(t: str) -> bool:
        nombrados = {c for c, _ in ambientes_en_linea(t)}
        return not nombrados or bool(nombrados & set(claves))

    out: list[str] = []
    for nota in dual.get("notas_texto_plano") or []:
        entera = _junto(nota)
        # el PDF junta columnas en un renglón: se queda cada pedazo que es de estos ambientes
        partes = [r for r in [*propios, *(g for g in generales if _vale(g))]
                  if len(_junto(r)) > 3 and _junto(r) in entera]
        if not partes and _vale(decodificar_cid(str(nota))) and (
                any(entera in _junto(r) for r in propios)
                or not any(len(_junto(r)) > 3 and (_junto(r) in entera or entera in _junto(r)) for r in ajenos + generales)):
            partes = [nota]  # no se pudo ubicar y no nombra a otro ambiente: vale como antes
        out.extend(p for p in partes if p not in out)
    return out


def recortar_lectura(dual: dict, claves: list[str]) -> dict:
    """La lectura del plano con solo los sectores de `claves`."""
    out = copy.deepcopy(dual)
    out["sectores"] = [s for s in out.get("sectores") or [] if str(s.get("tipo") or "") in claves]
    if out.get("notas_texto_plano") and out.get("textos_por_ambiente"):
        out["notas_texto_plano"] = notas_de_ambientes(dual, claves)
    for k in ("textos_por_ambiente", "circulos_por_ambiente"):
        if k in out:
            out[k] = {c: v for c, v in out[k].items() if c in claves}
    return out


def recortar_servicios(bd: dict, cols: dict, claves: list[str]) -> None:
    """Deja en `bd`/`cols` solo lo de estos ambientes y rearma el agregado que lee el cálculo. Modifica en el lugar."""
    spa = {k: dict(v) for k, v in (bd.pop("servicios_por_ambiente", None) or {}).items() if k in claves}
    origen = {k: v for k, v in (bd.pop("servicios_origen", None) or {}).items() if k.rpartition(".")[0] in claves}
    for k in ("pileta", "pileta_qty_cero", "zocalo", "anafe"):
        bd.pop(k, None)
    cols["anafe"] = bool(cols.get("anafe")) and "cocina" in claves
    if spa:
        ambientes = ambientes_del_quote(bd)
        con_anafe = [a for a in ambientes if "anafe" in a["servicios"]]
        todos = all((spa.get(a["clave"]) or {}).get("anafe") is not None for a in con_anafe)
        cols.pop("pileta", None)
        aplicar_servicios_por_ambiente(bd, cols, spa, ambientes, anafe_por_amb=todos and anafe_por_ambiente(ambientes))
        cols.setdefault("pileta", None)
    if origen:
        bd["servicios_origen"] = origen
