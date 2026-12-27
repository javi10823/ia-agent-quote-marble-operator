"""Lo que se cobra contra el despiece que el operador confirmó (vigía, código COBRADO_DISTINTO).

El chat arma sus propias piezas al calcular: puede perder un zócalo o cambiar una medida. Acá se compara
`verified_measurements` (lo confirmado) con `piece_details` (lo cobrado) y la mano de obra de faldón/regrueso.
Motor puro: avisa y nunca cambia un número.

La comparación es por MEDIDAS, no por nombre (el que calcula rotula como quiere): da igual el orden de los lados,
que las piezas iguales vengan agrupadas con cantidad y que una tira venga partida o unida. Lo cobrado de más
(piezas agregadas después de confirmar) no es un aviso.
"""
from __future__ import annotations

from itertools import combinations
from typing import Any

TOL = 0.01          # 1 cm
_EPS = 1e-9
_MAX_PARTES = 4     # en cuántos pedazos se admite que venga partida (o unida) una tira
_MAX_CANDIDATAS = 24


def _num(x: Any) -> float | None:
    if isinstance(x, dict):
        x = x.get("valor")
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _cant(d: dict) -> int:
    v = _num(d.get("quantity", d.get("cantidad")))
    return int(v) if v and v >= 1 else 1


def _fmt(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def _medida(a: float, b: float) -> str:
    return f"{_fmt(a)} × {_fmt(b)} m"


def _cerca(a: float, b: float, tol: float = TOL) -> bool:
    return abs(a - b) <= tol + _EPS


def _confirmadas(verificado: dict) -> list[dict]:
    """Una entrada por unidad física confirmada: mesadas (incluye patas y alzadas derivadas) y zócalos."""
    out: list[dict] = []
    for sec in verificado.get("sectores") or []:
        for t in (sec or {}).get("tramos") or []:
            nombre = str(t.get("descripcion") or "").strip() or "Mesada"
            largo, ancho = _num(t.get("largo_m")), _num(t.get("ancho_m"))
            if largo and ancho and largo > 0 and ancho > 0:
                area = largo * ancho * _cant(t)
                impreso = _num(t.get("m2"))
                out += [{"nombre": nombre, "a": largo, "b": ancho, "zocalo": False,
                         "area": (min(area, impreso) if impreso and impreso > 0 else area) / _cant(t)}] * _cant(t)
            for z in t.get("zocalos") or []:
                ml, alto = _num(z.get("ml")), _num(z.get("alto_m"))
                if alto is None:
                    from app.modules.quote_engine.dual_reader import _default_zocalo_alto

                    alto = _default_zocalo_alto()
                if not ml or ml <= 0 or alto <= 0:
                    continue  # ml 0 = el operador lo descartó
                tipo = "Alzada" if z.get("tipo") == "alzada" else "Zócalo"
                lado = str(z.get("lado") or "").strip()
                etiqueta = str(z.get("nombre") or "").strip() or f"{tipo} {lado}".strip()
                out += [{"nombre": f"{etiqueta} de {nombre}", "a": ml, "b": alto, "zocalo": True, "area": 0.0}] * _cant(z)
    return out


def _cobradas(piezas: list) -> list[dict]:
    out: list[dict] = []
    for p in piezas:
        a, b = _num(p.get("largo")), _num(p.get("dim2"))
        if a is None or b is None:
            continue
        out += [{"nombre": str(p.get("description") or "").strip(), "a": a, "b": b}] * _cant(p)
    return out


def _mismas(c: dict, p: dict, tol: float) -> bool:
    return (_cerca(c["a"], p["a"], tol) and _cerca(c["b"], p["b"], tol)) or (
        _cerca(c["a"], p["b"], tol) and _cerca(c["b"], p["a"], tol))


def _emparejar(conf: list[dict], cobr: list[dict]) -> tuple[list[dict], list[dict]]:
    """(confirmadas sin par, cobradas sin par): primero las medidas exactas, después con 1 cm de tolerancia."""
    libres = list(cobr)
    for tol in (0.001, TOL):
        resto = []
        for c in conf:
            i = next((i for i, p in enumerate(libres) if _mismas(c, p, tol)), None)
            if i is None:
                resto.append(c)
            else:
                libres.pop(i)
        conf = resto
    return conf, libres


def _otro_lado(u: dict, fondo: float) -> float | None:
    """El largo de la tira `u` si uno de sus lados es `fondo`."""
    if _cerca(u["b"], fondo):
        return u["a"]
    return u["b"] if _cerca(u["a"], fondo) else None


def _suma(objetivo: float, largos: list[float]) -> tuple[int, ...] | None:
    """Índices de 2 a 4 largos que suman `objetivo`."""
    largos = largos[:_MAX_CANDIDATAS]
    for k in range(2, _MAX_PARTES + 1):
        for idx in combinations(range(len(largos)), k):
            if _cerca(sum(largos[i] for i in idx), objetivo, TOL * k):
                return idx
    return None


def _quitar_partidas_y_unidas(faltan: list[dict], libres: list[dict]) -> tuple[list[dict], list[dict]]:
    """Saca lo que está cobrado igual pero cortado distinto (mismo fondo y mismo largo total)."""
    for fondo in [min(c["a"], c["b"]) for c in faltan]:
        grupo = [c for c in faltan if _cerca(min(c["a"], c["b"]), fondo)]
        tiras = [p for p in libres if _otro_lado(p, fondo) is not None]
        if grupo and tiras and _cerca(sum(max(c["a"], c["b"]) for c in grupo),
                                      sum(_otro_lado(p, fondo) for p in tiras), TOL * max(len(grupo), len(tiras))):
            faltan = [c for c in faltan if c not in grupo]
            libres = [p for p in libres if p not in tiras]
    for c in sorted(faltan, key=lambda c: -max(c["a"], c["b"])):   # una confirmada cobrada en pedazos
        fondo = min(c["a"], c["b"])
        cand = [i for i, p in enumerate(libres) if _otro_lado(p, fondo) is not None]
        idx = _suma(max(c["a"], c["b"]), [_otro_lado(libres[i], fondo) for i in cand])
        if idx:
            usados = {cand[i] for i in idx}
            libres = [p for i, p in enumerate(libres) if i not in usados]
            faltan.remove(c)
    for p in list(libres):                                          # varias confirmadas cobradas en una sola
        for fondo in (min(p["a"], p["b"]), max(p["a"], p["b"])):
            cand = [i for i, c in enumerate(faltan) if _cerca(min(c["a"], c["b"]), fondo)]
            idx = _suma(_otro_lado(p, fondo), [max(faltan[i]["a"], faltan[i]["b"]) for i in cand])
            if idx:
                usados = {cand[i] for i in idx}
                faltan = [c for i, c in enumerate(faltan) if i not in usados]
                libres.remove(p)
                break
    return faltan, libres


def _diferencias_de_piezas(verificado: dict, piezas: list[dict]) -> list[tuple[str, list]]:
    """[(texto, valor)] de las piezas confirmadas que no están cobradas como se confirmaron."""
    conf = _confirmadas(verificado)
    if not conf:
        return []
    cobr = _cobradas(piezas)
    if any(p.get("override") for p in piezas):
        # m² de planilla: ya incluye zócalos y frentes, así que solo vale comparar la superficie de las mesadas.
        mesadas = [c for c in conf if not c["zocalo"]]
        pedido = sum(c["area"] for c in mesadas)
        cobrado = sum((_num(p.get("m2_exacto")) or _num(p.get("m2")) or 0) * _cant(p) for p in piezas)
        margen = sum(TOL * (c["a"] + c["b"]) for c in mesadas)
        if cobrado + margen >= pedido:
            return []
        return [(f"Las mesadas confirmadas suman {_fmt(pedido)} m² y se cobran {_fmt(cobrado)} m².",
                 ["m2", round(pedido, 2), round(cobrado, 2), "planilla"])]

    faltan, libres = _quitar_partidas_y_unidas(*_emparejar(conf, cobr))
    grupos: dict[tuple, int] = {}
    for c in faltan:
        k = (c["nombre"], c["a"], c["b"])
        grupos[k] = grupos.get(k, 0) + 1
    out: list[tuple[str, list]] = []
    for (nombre, a, b), n in grupos.items():
        total = sum(1 for c in conf if (c["nombre"], c["a"], c["b"]) == (nombre, a, b))
        # La cobrada que más se le parece: comparte una de las dos medidas.
        parecida = next((p for p in libres if any(_cerca(x, y) for x, y in ((p["a"], a), (p["b"], b)))), None)
        if parecida:
            libres.remove(parecida)
            visto = _medida(parecida["a"], parecida["b"])
            texto = f"“{nombre}” se confirmó de {_medida(a, b)} y se está cobrando {visto}."
        elif total > n:
            visto = f"{total - n} de {total}"
            texto = f"“{nombre}” ({_medida(a, b)}): confirmaste {total} y se cobran {total - n}."
        else:
            visto = "nada"
            texto = f"“{nombre}” ({_medida(a, b)}) está en el despiece confirmado y no se está cobrando."
        out.append((texto, [nombre, _medida(a, b), n, visto]))
    return out


# (clave del despiece, texto en la mano de obra, nombre)
_BORDES = (("frentin", "armado frentín", "faldón/frentín"), ("regrueso", "regrueso", "regrueso"))


def _diferencias_de_bordes(verificado: dict, bd: dict) -> list[tuple[str, list]]:
    """Metros de faldón/frentín y regrueso confirmados contra los de la mano de obra."""
    from app.modules.quote_engine.calc_edit import active_edits

    if active_edits(bd):
        return []  # el operador corrigió líneas a mano: manda lo suyo
    out: list[tuple[str, list]] = []
    for clave, rotulo, nombre in _BORDES:
        if clave == "regrueso" and bd.get("regrueso_de_opciones"):
            continue  # los metros de regrueso los cambió el operador en Opciones
        items = [i for sec in verificado.get("sectores") or [] for t in (sec or {}).get("tramos") or []
                 for i in t.get(clave) or [] if isinstance(i, dict) and (_num(i.get("ml")) or 0) > 0]
        pedido = sum(_num(i.get("ml")) * _cant(i) for i in items)
        if not items:
            continue
        cobrado = sum(_num(m.get("quantity")) or 0 for m in bd.get("mo_items") or []
                      if rotulo in str(m.get("description") or "").lower())
        if cobrado + TOL * len(items) + _EPS >= pedido:
            continue
        out.append((f"En el despiece confirmaste {_fmt(pedido)} m de {nombre} y se cobran {_fmt(cobrado)} m.",
                    [nombre, round(pedido, 2), round(cobrado, 2), "ml"]))
    return out


def diferencias(bd: dict | None) -> list[tuple[str, list]]:
    """[(texto, valor)] entre lo confirmado y lo cobrado. `[]` sin despiece confirmado, sin piezas cobradas,
    en «solo productos» o si el cliente ya recibió el presupuesto (`_enviado`)."""
    bd = bd if isinstance(bd, dict) else {}
    verificado, piezas = bd.get("verified_measurements"), bd.get("piece_details")
    if not isinstance(verificado, dict) or not piezas or bd.get("_enviado") or bd.get("_quote_mode") == "products_only":
        return []
    return _diferencias_de_piezas(verificado, piezas) + _diferencias_de_bordes(verificado, bd)
