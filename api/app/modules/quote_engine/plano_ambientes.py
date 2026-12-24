"""Un plano con varios ambientes: cada pieza y cada texto van a SU ambiente.

Los lectores de planos pueden devolver todas las mesadas en un solo sector «cocina». Acá se separan por el nombre de
cada pieza, y los textos del PDF se agrupan por recuadro (posición de las palabras). Funciones puras, sin modelo.
Ante la duda no se separa: queda como antes, con un aviso para revisar. Se apaga con `plano_por_ambiente` en config.
"""
from __future__ import annotations

import re

from app.core import company_config
from app.modules.quote_engine.context_requirements import ambientes_config, ambientes_en_linea

_CORTE_MIN = 0.9       # una línea que cruza casi todo el recuadro lo divide
_HUECO = 3.0           # más de 3 alturas de letra entre dos palabras = otra celda
_LEYENDA = re.compile(r"=\s*\D+$")  # «Línea de trazos = zócalo» no dice nada del ambiente
_NUMERO = re.compile(r"\d+[.,]\d+")


def activo() -> bool:
    return bool(company_config.get("plano_por_ambiente", True))


def _cortar(caja: tuple, lineas: list, nivel: int = 0) -> list[tuple]:
    x0, top, x1, bottom = caja
    if nivel < 8:
        for l in lineas:
            lx0, lt, lx1, lb = l["x0"], l["top"], l["x1"], l["bottom"]
            if lb - lt < 1 and top + 5 < lt < bottom - 5 and min(lx1, x1) - max(lx0, x0) >= _CORTE_MIN * (x1 - x0):
                return _cortar((x0, top, x1, lt), lineas, nivel + 1) + _cortar((x0, lt, x1, bottom), lineas, nivel + 1)
            if lx1 - lx0 < 1 and x0 + 5 < lx0 < x1 - 5 and min(lb, bottom) - max(lt, top) >= _CORTE_MIN * (bottom - top):
                return _cortar((x0, top, lx0, bottom), lineas, nivel + 1) + _cortar((lx0, top, x1, bottom), lineas, nivel + 1)
    return [caja]


def _renglones(palabras: list[dict]) -> list[dict]:
    """Palabras → renglones, cortados donde hay un hueco grande (celdas o columnas distintas)."""
    filas: list[list[dict]] = []
    for p in sorted(palabras, key=lambda w: (w["top"], w["x0"])):
        if filas and abs(filas[-1][0]["top"] - p["top"]) <= 3:
            filas[-1].append(p)
        else:
            filas.append([p])
    out: list[dict] = []
    for fila in filas:
        previa = None
        for p in sorted(fila, key=lambda w: w["x0"]):
            if previa is None or p["x0"] - previa["x1"] > _HUECO * (p["bottom"] - p["top"]):
                out.append({"text": p["text"], "x": p["x0"], "top": p["top"]})
            else:
                out[-1]["text"] += " " + p["text"]
            previa = p
    return out


def _titulo(texto: str) -> str | None:
    """Ambiente que titula un recuadro: el renglón EMPIEZA con su nombre, es corto y no es un rótulo «algo: …»."""
    if ":" in texto or len(texto.split()) > 6:
        return None
    hallados = ambientes_en_linea(texto)
    if len({c for c, _ in hallados}) != 1 or not texto.lower().startswith(hallados[0][1].lower()):
        return None
    return hallados[0][0]


def leer_pagina(page) -> dict:
    """{zonas: [{clave, renglones, numeros, circulos}], renglones: [todo el texto, una celda por renglón]}."""
    palabras = page.extract_words(keep_blank_chars=False)
    derechas = page.filter(lambda o: o.get("object_type") != "char" or o.get("upright", True)).extract_words()
    lineas = list(page.lines or [])
    zonas, cajas = [], []
    for x0, top, x1, bottom in _cortar((0, 0, float(page.width), float(page.height)), lineas):
        def _adentro(o, x0=x0, top=top, x1=x1, bottom=bottom):
            return x0 <= (o["x0"] + o["x1"]) / 2 < x1 and top <= (o["top"] + o["bottom"]) / 2 < bottom

        renglones = _renglones([p for p in derechas if _adentro(p)])
        titulos = {t for r in renglones if (t := _titulo(r["text"]))}
        if len(titulos) != 1:
            continue
        cajas.append(_adentro)
        numeros = set()
        for p in (p for p in palabras if _adentro(p)):
            for t in (p["text"], p["text"][::-1]):  # las cotas verticales salen al revés
                numeros.update(round(float(n.replace(",", ".")), 2) for n in _NUMERO.findall(t))
        circulos = sum(1 for c in page.curves or [] if _adentro(c) and c["width"] < 60 and abs(c["width"] - c["height"]) < 2)
        zonas.append({
            "clave": titulos.pop(),
            "renglones": [r["text"] for r in renglones if not _titulo(r["text"]) and not _LEYENDA.search(r["text"])],
            "numeros": sorted(numeros), "circulos": circulos,
        })
    sueltas = [p for p in derechas if not any(dentro(p) for dentro in cajas)]
    return {"zonas": zonas, "renglones": [r["text"] for r in _renglones(derechas)],
            "generales": [r["text"] for r in _renglones(sueltas)]}


def _clave_de(tramo: dict) -> str | None:
    claves = {c for c, _ in ambientes_en_linea(tramo.get("descripcion"))}
    return next(iter(claves)) if len(claves) == 1 else None


def _medidas_en(tramo: dict, numeros: list) -> bool:
    """Al menos una medida de la pieza está escrita en su recuadro (la otra puede salir de restar cotas)."""
    vals = [(tramo.get(k) or {}).get("valor") for k in ("largo_m", "ancho_m")]
    vals = [round(float(v), 2) for v in vals if v]
    return not vals or any(v in numeros for v in vals)


def separar_sectores(dual: dict, pagina: dict | None, notas: list | tuple = (), pedidos: list | tuple = ()) -> None:
    """Separa el sector único en uno por ambiente y anota los textos de cada recuadro. Modifica `dual`.

    `notas` (del plano) y `pedidos` (del operador): si hablan de pileta, zócalo o anafe sin decir de qué ambiente y
    no hay un recuadro por ambiente, no se separa: separado, eso se perdería y se preguntaría. Con recuadros, de las
    notas cuentan solo las de afuera; las de adentro ya son de su ambiente."""
    sectores = dual.get("sectores") or []
    zonas = (pagina or {}).get("zonas") or []
    avisos: list[str] = []
    repetidos = {z["clave"] for z in zonas if sum(1 for y in zonas if y["clave"] == z["clave"]) > 1}
    cfg = ambientes_config()

    def _etiqueta(c: str) -> str:
        return (cfg.get(c) or {}).get("etiqueta") or c.title()

    if len(sectores) == 1 and sectores[0].get("tramos"):
        unico = sectores[0]
        grupos: dict[str, list] = {}
        claves = [_clave_de(t) for t in unico["tramos"]]
        for c, t in zip(claves, unico["tramos"]):
            grupos.setdefault(c, []).append(t)
        por_zona = {z["clave"]: z for z in zonas}
        varios = len({c for c in claves if c} | set(por_zona)) >= 2
        mal = repetidos or None in grupos or len(grupos) < 2 or any(
            c in por_zona and not _medidas_en(t, por_zona[c]["numeros"]) for c, ts in grupos.items() for t in ts)
        from app.modules.quote_engine.precarga_plano import leer_texto
        se_pierde = any(c not in por_zona for c in grupos) and any(
            not nombrados for t in [*((pagina or {}).get("generales") or [] if zonas else notas), *pedidos]
            for *_, nombrados in leer_texto(str(t)))
        if varios and mal:
            avisos.append("El plano parece tener varios ambientes y no se pudieron separar con seguridad: "
                          "revisá a qué ambiente va cada pieza.")
        elif not mal and not se_pierde:
            textos = [str(a.get("texto") or "") for a in unico.get("ambiguedades") or [] if isinstance(a, dict)]
            nuevos = []
            for i, (c, ts) in enumerate(grupos.items()):
                nombres = {str(t.get("descripcion") or "").split(" — tramo")[0].replace(" (con pileta)", "") for t in ts}
                propias = [a for a, txt in zip(unico.get("ambiguedades") or [], textos) if any(n in txt for n in nombres)]
                sector = {**unico, "id": f"sector_{c}", "tipo": c, "etiqueta": _etiqueta(c), "tramos": ts,
                          "ambiguedades": propias}
                if isinstance(unico.get("m2_total"), dict):
                    sector["m2_total"] = {**unico["m2_total"],
                                          "valor": round(sum(float((t.get("m2") or {}).get("valor") or 0) for t in ts), 2)}
                nuevos.append(sector)
            repartidas = [a for s in nuevos for a in s["ambiguedades"]]
            nuevos[0]["ambiguedades"] = nuevos[0]["ambiguedades"] + [
                a for a in unico.get("ambiguedades") or [] if a not in repartidas]
            dual["sectores"] = sectores = nuevos
            # Un ambiente sin recuadro, dibujado dentro del de otro (la isla en el de la cocina): se anota de quién.
            for c in (c for c in grupos if zonas and c not in por_zona):
                largos = {round(float(v), 2) for t in grupos[c] if (v := (t.get("largo_m") or {}).get("valor"))}
                for z in zonas:
                    if z["clave"] in grupos and largos & set(z["numeros"]):
                        dual.setdefault("comparten_recuadro", {}).setdefault(z["clave"], []).append(c)
    presentes = {str(s.get("tipo") or "") for s in sectores}
    faltan = [z["clave"] for z in zonas if z["clave"] not in presentes]
    if faltan and not avisos and len(sectores) >= 2:
        avisos.append("El plano tiene recuadros sin ninguna pieza leída: " + ", ".join(map(_etiqueta, faltan)) + ".")
    textos_amb = {z["clave"]: z["renglones"] for z in zonas if z["clave"] in presentes and z["clave"] not in repetidos}
    if textos_amb and len(sectores) >= 2:
        dual["textos_por_ambiente"] = textos_amb
        dual["textos_generales"] = list((pagina or {}).get("generales") or [])
        dual["circulos_por_ambiente"] = {z["clave"]: z["circulos"] for z in zonas if z["clave"] in textos_amb}
    if avisos and sectores:
        sectores[0].setdefault("ambiguedades", []).extend({"tipo": "REVISION", "texto": a} for a in avisos)
