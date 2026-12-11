"""Puntaje (0 a 100 %) de la lectura de planos contra lo que cobró el taller.

Funciones puras, sin red: reciben las métricas de una corrida (`bench_planos.metricas`)
y el `esperado.json` del caso. Nunca puntúan precios.

Dimensiones de la Lectura y su peso:
    m² 30 · piezas 25 · zócalo 15 · faldón 15 · tramos en blanco 15
Si una dimensión no tiene vara en el caso (o está marcada dudosa), se saca y el resto se
repondera: el reporte muestra la cobertura. Un caso con servicios medidos pesa
0,7 Lectura + 0,3 Servicios.
Global = media de los casos (cada plano pesa igual). El peso de Servicios en el global
es proporcional a la cobertura (casos con servicios / casos), con tope en 8 de 12.
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from comparar_servicios import _norm, coincide, emparejar  # noqa: E402

PESOS_LECTURA = {"m2": 30, "piezas": 25, "zocalo": 15, "faldon": 15, "blanco": 15}
PESO_SERVICIOS = 0.30
COBERTURA_PLENA = 8  # casos con servicios a partir de los cuales Servicios pesa el 30 % entero
TOL_PIEZA_M = 0.01 + 1e-9  # el 1e-9 evita que 0,45-0,44 (=0,010000000000000009) caiga fuera de ±1 cm


def _lineal(err: float, ok: float, cero: float) -> float:
    if err <= ok:
        return 1.0
    if err >= cero:
        return 0.0
    return 1.0 - (err - ok) / (cero - ok)


def puntaje_m2(got: float, exp: float) -> float:
    if not exp:
        return 1.0 if not got else 0.0
    err = abs(got - exp) / exp
    return _lineal(err, 0.02, 0.15)


def puntaje_zocalo(got: float, exp: float) -> float:
    if not exp:
        return 1.0 if got < 0.05 else 0.0
    err = abs(got - exp)
    return _lineal(err, max(0.10, 0.03 * exp), max(1.0, 0.25 * exp))


def puntaje_blanco(got: int, exp: int) -> float:
    """Inventar una medida donde el taller dejó en blanco vale 0; dejar en blanco algo con
    cota es un error menor (ya lo castigan m² y piezas)."""
    if got == exp:
        return 1.0
    return 0.0 if got < exp else 0.5


def puntaje_faldon(got: int, exp: int) -> float:
    return 1.0 if got == exp else 0.0


def puntaje_piezas(got: list[dict], exp: list[dict]) -> float:
    """2·aciertos / (esperadas + del sistema). Largo y ancho intercambiables, ±1 cm,
    cada pieza se usa una sola vez. Cuenta `cant` repitiendo la pieza."""
    def aplanar(ps):
        out = []
        for p in ps:
            out += [(p["l"], p["a"])] * int(p.get("cant", 1))
        return out

    g, e = aplanar(got), aplanar(exp)
    if not g and not e:
        return 1.0
    libres = list(range(len(g)))
    aciertos = 0
    for l, a in e:
        for i in libres:
            gl, ga = g[i]
            if (abs(gl - l) <= TOL_PIEZA_M and abs(ga - a) <= TOL_PIEZA_M) or \
               (abs(gl - a) <= TOL_PIEZA_M and abs(ga - l) <= TOL_PIEZA_M):
                libres.remove(i)
                aciertos += 1
                break
    return 2 * aciertos / (len(g) + len(e))


def puntaje_servicios(esperado: dict, mo_items: list[dict]) -> float | None:
    """Por línea esperada: tipo y cantidad bien 1; tipo bien y cantidad mal 0,5; falta 0.
    Cada servicio de más suma 1 al divisor (2 si el taller dijo que no lo cobra).
    Unidades exactas; ml y m² con ±2 %; un servicio partido en varias líneas se suma."""
    exp = esperado.get("servicios")
    if not exp or not mo_items:
        return None  # sin vara o sin cálculo: "sin medición", nunca 0
    emparejados, usados = emparejar(esperado, mo_items)
    suma = 0.0
    for e, idxs, cant in emparejados:
        if idxs is not None:
            suma += 1.0 if coincide(cant, e["cantidad"]) else 0.5
    extra = 0.0
    for i, it in enumerate(mo_items):
        if i in usados:
            continue
        prohibido = any(_norm(n) in _norm(it.get("description", ""))
                        for n in esperado.get("servicios_no_cobrados", []))
        extra += 2 if prohibido else 1
    return suma / (len(exp) + extra)


def _dudosa(esperado: dict, campo: str) -> bool:
    return (esperado.get("vara") or {}).get(campo) == "dudosa"


def dibujado(esperado: dict, campo: str, clave_fuera: str) -> float:
    """Lo que el plano muestra: lo que cobró el taller menos lo que agregó en obra sin dibujarlo
    (`fuera_de_plano` de esperado.json). Sin ese campo, el esperado tal cual."""
    return round(esperado[campo] - ((esperado.get("fuera_de_plano") or {}).get(clave_fuera) or 0), 2)


def peso_servicios(con_servicios: int) -> float:
    """Peso de Servicios en el caso: proporcional a cuántos casos lo tienen medido."""
    return PESO_SERVICIOS * min(1.0, con_servicios / COBERTURA_PLENA)


def puntuar_corrida(m: dict, esperado: dict, mo_items: list[dict] | None = None,
                    incluir_dudosos: bool = False, peso_serv: float = PESO_SERVICIOS) -> dict:
    """Puntaje de una corrida. Devuelve {dim: 0..1 | None, 'lectura', 'servicios', 'caso'}."""
    dims: dict[str, float | None] = {}
    dims["m2"] = puntaje_m2(m["m2_mesadas"], dibujado(esperado, "m2_mesadas", "m2")) if "m2_mesadas" in esperado else None
    dims["zocalo"] = puntaje_zocalo(m["zocalo_ml"], dibujado(esperado, "zocalo_ml", "zocalo_ml")) if "zocalo_ml" in esperado else None
    dims["blanco"] = (puntaje_blanco(m["tramos_en_blanco"], esperado["tramos_en_blanco"])
                      if "tramos_en_blanco" in esperado else None)
    dims["faldon"] = puntaje_faldon(m["faldones"], esperado["faldones"]) if "faldones" in esperado else None
    dims["piezas"] = (puntaje_piezas(m.get("piezas_det") or [], esperado["piezas"])
                      if esperado.get("piezas") and "piezas_det" in m else None)
    if not incluir_dudosos:
        for campo in dims:
            if _dudosa(esperado, campo):
                dims[campo] = None
    medidas = {k: v for k, v in dims.items() if v is not None}
    peso = sum(PESOS_LECTURA[k] for k in medidas)
    lectura = sum(PESOS_LECTURA[k] * v for k, v in medidas.items()) / peso if peso else None
    serv = puntaje_servicios(esperado, mo_items or []) if not _dudosa(esperado, "servicios") or incluir_dudosos else None
    if lectura is None:
        caso = None
    elif serv is None:
        caso = lectura
    else:
        caso = (1 - peso_serv) * lectura + peso_serv * serv
    return {"dims": dims, "lectura": lectura, "servicios": serv, "caso": caso,
            "cobertura": f"{len(medidas)}/{len(PESOS_LECTURA)}"}


def corrida_fallida() -> dict:
    """Una corrida que dio error (modelo caído, timeout) vale 0: es un fallo real del sistema."""
    return {"dims": {}, "lectura": 0.0, "servicios": None, "caso": 0.0, "cobertura": "falla", "fallida": True}


def agregar_caso(corridas: list[dict]) -> dict:
    """Media, mínimo y estabilidad (% de corridas con el mismo juego de piezas) de un caso."""
    valores = [c["caso"] for c in corridas if c["caso"] is not None]
    if not valores:
        return {"media": None, "min": None, "max": None, "estabilidad": None, "n": len(corridas), "fallas": 0}
    firmas = [tuple(sorted((p["l"], p["a"]) for p in c.get("piezas_det") or [])) or
              (c["dims"].get("m2"), c["dims"].get("zocalo")) for c in corridas]
    moda = max(set(firmas), key=firmas.count)
    lect = [c["lectura"] for c in corridas if c.get("lectura") is not None]
    serv = [c["servicios"] for c in corridas if c.get("servicios") is not None]
    return {"media": statistics.mean(valores), "min": min(valores), "max": max(valores),
            "lectura": statistics.mean(lect) if lect else None,
            "servicios": statistics.mean(serv) if serv else None,
            "estabilidad": firmas.count(moda) / len(firmas), "n": len(corridas),
            "fallas": sum(1 for c in corridas if c.get("fallida"))}


def global_(casos: dict[str, dict], con_servicios: set[str]) -> dict:
    """Global = media de las medias (cada plano pesa igual) y piso = media de los mínimos."""
    medias = [c["media"] for c in casos.values() if c["media"] is not None]
    pisos = [c["min"] for c in casos.values() if c["min"] is not None]
    lect = [c["lectura"] for c in casos.values() if c.get("lectura") is not None]
    serv = [c["servicios"] for c in casos.values() if c.get("servicios") is not None]
    return {"lectura": statistics.mean(lect) if lect else None,
            "servicios": statistics.mean(serv) if serv else None,
            "global": statistics.mean(medias) if medias else None,
            "piso": statistics.mean(pisos) if pisos else None,
            "casos": len(medias), "con_servicios": len(con_servicios)}


def regresiones(actual: dict[str, dict], base: dict[str, dict]) -> list[str]:
    """Un caso regresó si su media baja >5 pts Y queda fuera de la franja mín-máx de la base;
    si la base era 100 % estable (franja de un punto), cualquier baja cuenta."""
    out = []
    for caso, a in actual.items():
        b = base.get(caso)
        if not b or a["media"] is None or b["media"] is None:
            continue
        baja = b["media"] - a["media"]
        fuera = a["media"] < b["min"] - 1e-9
        # con pocas corridas (N<5) una sola mala no prueba nada: la regla de "base 100 % estable" no aplica
        estable = ((b["estabilidad"] or 0) >= 0.999 and b["max"] - b["min"] < 1e-9
                   and (a.get("n") or 5) >= 5)
        if fuera and (baja > 0.05 or estable and baja > 1e-9):
            out.append(f"{caso}: {b['media']*100:.1f} → {a['media']*100:.1f}")
    return out


def reporte_md(casos: dict[str, dict], g: dict, entorno: dict, regr: list[str]) -> str:
    def p(x):
        return "—" if x is None else f"{x*100:.1f}"

    serv_txt = f"{p(g.get('servicios'))} % ({g['con_servicios']}/{g['casos']} casos medidos)" if g.get("servicios") is not None else "sin medir"
    L = [f"# Acierto global — {p(g['global'])} % (vara confiable, {g['casos']} casos) · piso {p(g['piso'])} %",
         f"Desglose: lectura del despiece {p(g.get('lectura'))} % · servicios del cálculo {serv_txt}. "
         f"Entorno: " + ", ".join(f"{k}={v}" for k, v in entorno.items()), "",
         "| caso | n | fallas | infra | media | mín | estab. | cobertura | falta para 100 |", "|---|---|---|---|---|---|---|---|---|"]
    for caso, c in sorted(casos.items(), key=lambda kv: (kv[1]["media"] is None, kv[1]["media"] or 0)):
        falta = None if c["media"] is None else (1 - c["media"]) * 100
        est = c["estabilidad"]
        est_txt = "—" if est is None else f"{est * 100:.0f} %" + (" ⚠️" if est < 0.8 else "")
        falta_txt = "—" if falta is None else f"{falta:.1f}"
        L.append(f"| {caso} | {c['n']} | {c.get('fallas', 0)} | {c.get('infra', 0)} | {p(c['media'])} | {p(c['min'])} | {est_txt} | "
                 f"{c.get('cobertura', '')} | {falta_txt} |")
    L += ["", "Regresiones: " + ("; ".join(regr) if regr else "ninguna")]
    return "\n".join(L) + "\n"
