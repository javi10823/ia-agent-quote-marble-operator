"""Un plano de varias páginas: cada hoja se lee por separado y acá se juntan en un solo despiece.

Cada pieza queda marcada con su página. Los textos de cada hoja se atribuyen al ambiente que dibuja, para que lo escrito
(pileta, zócalo, anafe) se cargue solo y no se pregunte. Una pieza que mide igual que otra de una hoja anterior del
mismo ambiente puede ser la misma vista dos veces: se marca para que el operador decida, nunca se borra sola."""
from __future__ import annotations

import copy
import io
import logging

from app.core import company_config
from app.modules.quote_engine import lectura_fallas
from app.modules.quote_engine.context_requirements import ambientes_config, normalizar_ambiente
from app.modules.quote_engine.plano_ambientes import _LEYENDA, _titulo

_LISTAS = ("notas_texto_plano", "notas_del_plano", "cotas_leidas_por_vision", "cotas_sin_usar")


# Palabras que hacen pensar en una obra de edificio: esos PDF siguen por su camino aparte, no por la lectura por hojas.
_DE_EDIFICIO = ("tipolog", "edificio", "fideicomiso", "unidades", "departamento", "depto", "dpto", "ventus", "montevideo")


def parece_edificio(*textos) -> bool:
    todo = " ".join(str(t or "") for t in textos).lower()
    return any(p in todo for p in _DE_EDIFICIO)


def preparar(plan_bytes: bytes, dpi: int) -> list[dict]:
    """Las páginas 2 en adelante (hasta el máximo de Configuración), listas para leer. Si una no se puede preparar va
    sin imagen: se avisa que esa página no se leyó."""
    import pdfplumber
    from pdf2image import convert_from_bytes

    from app.modules.quote_engine import plano_ambientes
    from app.modules.quote_engine.cotas_extractor import (
        extract_cotas_from_drawing, extract_specs_from_table, format_cotas_for_prompt,
    )
    from app.modules.quote_engine.notas_servicios import decodificar_cid

    hojas: list[dict] = []
    try:
        with pdfplumber.open(io.BytesIO(plan_bytes)) as pdf:
            for n, page in enumerate(pdf.pages[: company_config.max_paginas_plano()], start=1):
                if n == 1:
                    continue
                hoja: dict = {"pagina": n}
                hojas.append(hoja)
                try:
                    img = convert_from_bytes(plan_bytes, dpi=dpi, first_page=n, last_page=n)[0]
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=85)
                    hoja["draw_bytes"] = buf.getvalue()
                    ancho = float(getattr(page, "width", 0) or 1e9)
                    cotas = extract_cotas_from_drawing(page, table_x0=ancho, dpi=dpi)
                    if cotas:
                        hoja.update(cotas=list(cotas), cota_values=[c.value for c in cotas],
                                    cotas_text=format_cotas_for_prompt(cotas))
                    hoja["notas"] = extract_specs_from_table(page, table_x0=ancho)
                    hoja["texto"] = decodificar_cid(page.extract_text() or "")
                    if plano_ambientes.activo():
                        hoja["plan_pagina"] = plano_ambientes.leer_pagina(page)
                except Exception:  # noqa: BLE001 — se lee lo que se pueda de esa hoja
                    logging.exception(f"[varias-paginas] no se pudo preparar la página {n}")
    except Exception:  # noqa: BLE001 — sin hojas extra se lee la primera, como antes
        logging.exception("[varias-paginas] no se pudo abrir el PDF")
    return hojas


def _clave(sector: dict) -> str:
    return normalizar_ambiente(sector.get("tipo"))


def _medidas(tramo: dict) -> tuple | None:
    vals = [(tramo.get(k) or {}).get("valor") for k in ("largo_m", "ancho_m")]
    return tuple(sorted(round(float(v), 2) for v in vals)) if all(vals) else None


def _sin_rotulos(renglones: list | None) -> list:
    """Sin los carteles sueltos del dibujo («PILETA» adentro de la pileta) ni el título de la hoja: no dicen qué lleva y
    harían dudar de lo que sí está escrito."""
    return [r for r in renglones or [] if r.strip().lower() not in ("pileta", "bacha")
            and not _titulo(r) and not _LEYENDA.search(r)]


def _titulos(pagina: dict | None) -> set[str]:
    """Los ambientes con los que se titula una hoja (recuadros; sin recuadros, sus renglones de título)."""
    zonas = (pagina or {}).get("zonas") or []
    if zonas:
        return {z["clave"] for z in zonas}
    return {t for r in (pagina or {}).get("renglones") or [] if (t := _titulo(r))}


def _poner_ambiente(dual: dict, pagina: dict | None, n: int) -> None:
    """El lector devuelve «cocina» cuando no sabe de qué ambiente es. En un plano de varias hojas manda el título de la
    hoja: si no, el baño de la hoja 2 quedaría como parte de la cocina. Sin título se avisa."""
    genericos = [s for s in dual.get("sectores") or [] if s.get("tramos") and _clave(s) == "cocina"]
    if len(genericos) != 1 or len([s for s in dual.get("sectores") or [] if s.get("tramos")]) != 1:
        return  # el lector (o la separación por recuadros) ya distinguió ambientes
    titulos = _titulos(pagina)
    if len(titulos) == 1:
        clave = titulos.pop()
        if clave != "cocina":
            sector = genericos[0]
            sector.update(tipo=clave, id=f"sector_{clave}",
                          etiqueta=(ambientes_config().get(clave) or {}).get("etiqueta") or clave.title())
    else:
        lectura_fallas.avisar(dual, f"La hoja no dice de qué ambiente es y quedó como cocina: revisalo"
                                    f"{' y fijate cuántas piletas van' if n > 1 else ''}.")


def _textos(dual: dict, pagina: dict | None) -> tuple[dict, dict, list]:
    """(textos por ambiente, círculos por ambiente, textos sueltos) de una hoja."""
    if dual.get("textos_por_ambiente"):  # la hoja traía varios ambientes y ya se separaron
        return (dual["textos_por_ambiente"], dual.get("circulos_por_ambiente") or {},
                list(dual.get("textos_generales") or []))
    claves = {_clave(s) for s in dual.get("sectores") or [] if s.get("tramos")}
    if not pagina or len(claves) != 1:
        return {}, {}, _sin_rotulos((pagina or {}).get("renglones"))
    clave = claves.pop()
    zonas = pagina.get("zonas") or []
    if len(zonas) == 1:
        return ({clave: _sin_rotulos(zonas[0]["renglones"])}, {clave: zonas[0]["circulos"]},
                _sin_rotulos(pagina.get("generales")))
    propios = _sin_rotulos(pagina.get("renglones"))
    return ({clave: propios}, {}, []) if not zonas else ({}, {}, propios)


def juntar(hojas: list[tuple[int, dict | None, dict | None]]) -> dict | None:
    """`hojas` = [(número, lectura o None si falló, textos de la página)]. None si no se pudo leer ninguna."""
    leidas = [(n, d, p) for n, d, p in hojas if d and not d.get("error")]
    if not leidas:
        return None
    out = copy.deepcopy(leidas[0][1])
    sectores: list[dict] = []
    textos: dict[str, list] = {}
    circulos: dict[str, int] = {}
    generales: list[str] = []
    listas: dict[str, list] = {}
    rotulo: dict = {}
    materiales: set[str] = set()
    vistas: dict[tuple, int] = {}
    sin_recuadro: set[str] = set()
    usados: set = set()
    for n, dual, pagina in leidas:
        dual = copy.deepcopy(dual)
        if len(hojas) > 1:
            _poner_ambiente(dual, pagina, n)
        for sector in dual.get("sectores") or []:
            if n > 1:
                sector["id"] = f"{sector.get('id')}_p{n}"
            for tramo in sector.get("tramos") or []:
                if tramo.get("id") in usados:  # «t<n>»: es el formato que la pantalla numera
                    k = len(usados) + 1
                    while f"t{k}" in usados:
                        k += 1
                    tramo["id"] = f"t{k}"
                usados.add(tramo.get("id"))
                tramo["pagina"] = n
                if medidas := _medidas(tramo):
                    antes = vistas.setdefault((_clave(sector), medidas), n)
                    if antes != n:
                        tramo["repetida_de_pagina"] = antes
            sectores.append(sector)
        t, c, g = _textos(dual, pagina)
        for clave, renglones in t.items():
            textos.setdefault(clave, []).extend(renglones)
            if clave not in c:  # hoja sin recuadro titulado: lo que no dice no se da por «no lleva»
                sin_recuadro.add(clave)
        for clave, cuantos in c.items():
            circulos[clave] = max(circulos.get(clave, 0), cuantos)
        generales += [x for x in g if x not in generales]
        for k in _LISTAS:
            listas.setdefault(k, []).extend(dual.get(k) or [])
        for k, v in (dual.get("rotulo_plano") or {}).items():
            rotulo.setdefault(k, v)
            if k == "material":
                materiales.add(" ".join(str(v).lower().split()))
        for clave, vecinos in (dual.get("comparten_recuadro") or {}).items():
            out.setdefault("comparten_recuadro", {}).setdefault(clave, []).extend(vecinos)
        for aviso in dual.get(lectura_fallas.CLAVE_AVISOS) or []:
            lectura_fallas.avisar(out, f"Página {n}: {aviso}" if len(hojas) > 1 else aviso)
    out["sectores"] = sectores
    if len(hojas) > 1:  # los m² impresos son de cada hoja: comparados contra todas las piezas darían avisos falsos
        out.pop("plan_areas_m2", None)
    out["sin_recuadro"] = sorted(sin_recuadro)
    if len(materiales) > 1:  # hojas con materiales distintos: lo decide lo escrito en cada ambiente
        rotulo.pop("material", None)
    for k, v in (("textos_por_ambiente", textos), ("circulos_por_ambiente", circulos), ("textos_generales", generales),
                 ("rotulo_plano", rotulo), *listas.items()):
        if v:
            out[k] = v
        else:
            out.pop(k, None)
    out["sin_texto_en_plano"] = any(d.get("sin_texto_en_plano") for _n, d, _p in leidas)
    out["paginas_leidas"] = [n for n, _d, _p in leidas]
    for n, dual, _p in hojas:
        if not dual or dual.get("error"):
            lectura_fallas.avisar(out, f"No se pudo leer la página {n}: cargá sus piezas a mano o volvé a subir el plano.")
        elif not any(s.get("tramos") for s in dual.get("sectores") or []):
            lectura_fallas.avisar(out, f"En la página {n} no encontré ninguna pieza: fijate que no falte.")
    return out
