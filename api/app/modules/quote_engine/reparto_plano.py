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
    distintos = {" ".join(_plano(x).split()) for m, _d in leidos.values() for x in m}
    varios = len(distintos) + any(d for _m, d in leidos.values()) >= 2
    if operador_decide(pedidos, claves):
        # si no nombró material, se le avisa que el plano traía varios y quedó uno solo
        nombro = any(re.search(rf"\b(?:{_FAMILIAS})\b", _plano(t)) for t in pedidos
                     if t and not t.startswith(("[", "(adjunt")))
        return [], varios and not nombro
    if any(d or not m for m, d in leidos.values()) or any(a["clave"] == "_otro" for a in ambientes):
        # con un solo material en todo el plano no hay nada que repartir: no se avisa
        return [], varios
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
    renglones = [(c, r) for c, rs in textos.items() for r in rs or []]
    renglones += [(None, g) for g in dual.get("textos_generales") or []]

    def _vale(texto: str, zona: str | None) -> bool:
        # si nombra ambientes, mandan esos aunque esté dibujado en el recuadro de otro; «todos» vale para todos
        nombrados = {c for c, _ in ambientes_en_linea(texto)}
        if nombrados:
            return bool(nombrados & set(claves))
        return zona is None or zona in claves or bool(re.search(r"\btod[oa]s\b", _plano(texto)))

    out: list[str] = []
    for nota in dual.get("notas_texto_plano") or []:
        entera = _junto(nota)
        # el PDF junta columnas en un renglón: se queda cada pedazo que es de estos ambientes
        partes = [r for z, r in renglones if len(_junto(r)) > 3 and _junto(r) in entera and _vale(r, z)]
        if not partes:
            dentro = [(z, r) for z, r in renglones if entera in _junto(r)]
            ubicada = dentro or any(len(_junto(r)) > 3 and _junto(r) in entera for _z, r in renglones)
            if any(_vale(r, z) for z, r in dentro) or (not ubicada and _vale(decodificar_cid(str(nota)), None)):
                partes = [nota]  # pedazo de un renglón propio, o no se pudo ubicar: vale como antes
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
