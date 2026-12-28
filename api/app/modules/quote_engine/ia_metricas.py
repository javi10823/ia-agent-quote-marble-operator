"""Datos de la IA: métricas mensuales y veredicto «¿conviene un modelo propio?».

`calcular_metricas` es una función PURA: recibe las filas ya leídas (casos y llamadas a la IA) y los
umbrales, y devuelve todo lo que muestra la pestaña «Datos de la IA». `leer_y_calcular` hace el I/O.

Reglas (las cifras salen de `modelo_propio.*` en la configuración):
- Un caso cuenta si su estado es «verificado». Se ubica en el mes de `tiempos.creado` (o, si falta, de su alta).
- % de piezas corregidas = (corregidas + inventadas + faltantes) / tramos que leyó la IA. Solo los meses con
  `casos_min_por_mes` casos o más son «válidos» y entran en la tendencia.
- El costo de IA sale de `token_usage` completo (todos los orígenes), no solo de los casos.
- Conviene = casos acumulados >= casos_minimos Y (la IA dejó de mejorar O leer planos cuesta mucho más que hostear).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from statistics import median
from typing import Any, Iterable
from zoneinfo import ZoneInfo

AR_TZ = ZoneInfo("America/Argentina/Buenos_Aires")


def _a_datetime(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        d = v
    elif isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _clave_mes(d: datetime) -> str:
    d = d.astimezone(AR_TZ)
    return f"{d.year:04d}-{d.month:02d}"


def _meses_hasta(ahora: datetime, cantidad: int) -> list[str]:
    a = ahora.astimezone(AR_TZ)
    y, m = a.year, a.month
    out = []
    for _ in range(cantidad):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _num(v: Any) -> float:
    try:
        return float(v) if not isinstance(v, bool) and v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _mediana(valores: list[float], dec: int = 4) -> float | None:
    return round(median(valores), dec) if valores else None


def _segundos(creado: Any, pdf: Any) -> float | None:
    a, b = _a_datetime(creado), _a_datetime(pdf)
    if a is None or b is None:
        return None
    s = (b - a).total_seconds()
    return s if s >= 0 else None


def _pct(v: float | None) -> str:
    return "sin datos" if v is None else f"{v:.1f}".replace(".", ",") + " %"


def calcular_metricas(casos: Iterable[dict], usos: Iterable[dict], config: dict, ahora: datetime, meses: int = 6) -> dict:
    """`casos`: [{estado, creado, datos}]; `usos`: [{created_at, origen, cost_usd}]; `config`: los 6 umbrales de modelo_propio."""
    casos_minimos = int(config["casos_minimos"])
    meses_estancado = int(config["meses_estancado"])
    mejora_min = float(config["mejora_minima_pp"])
    min_por_mes = int(config["casos_min_por_mes"])
    hosting = float(config["costo_hosting_mensual_usd"])
    factor = float(config["factor_costo"])

    claves = _meses_hasta(ahora, max(1, int(meses)))
    primero = claves[0]

    # ── casos verificados por mes (y los anteriores a la ventana, para el acumulado) ──
    por_mes: dict[str, list[dict]] = {k: [] for k in claves}
    antes = 0
    for c in casos:
        if c.get("estado") != "verificado":
            continue
        datos = c.get("datos") or {}
        d = _a_datetime((datos.get("tiempos") or {}).get("creado")) or _a_datetime(c.get("creado"))
        if d is None:
            continue
        k = _clave_mes(d)
        if k in por_mes:
            por_mes[k].append(datos)
        elif k < primero:
            antes += 1

    # ── costo de IA por mes y por origen (todo token_usage) ──
    costo_mes: dict[str, float] = {k: 0.0 for k in claves}
    costo_origen: dict[str, dict[str, float]] = {k: {} for k in claves}
    por_etapa: dict[str, list[dict]] = {}
    for u in usos:
        d = _a_datetime(u.get("created_at"))
        if d is None:
            continue
        k = _clave_mes(d)
        if k not in costo_mes:
            continue
        o = u.get("origen") or "agente"
        c = _num(u.get("cost_usd"))
        costo_mes[k] += c
        costo_origen[k][o] = costo_origen[k].get(o, 0.0) + c
        if u.get("etapa"):
            por_etapa.setdefault(str(u["etapa"]), []).append(u)

    filas = []
    acumulado = antes
    motivos_total: Counter = Counter()
    for k in claves:
        datos_mes = por_mes[k]
        acumulado += len(datos_mes)
        tramos_ia = tramos_mal = con_precision = 0
        errores = {"corregidas": 0, "inventadas": 0, "faltantes": 0}
        motivos: Counter = Counter()
        costos, tiempos, alertas = [], [], []
        for d in datos_mes:
            p = d.get("precision")
            if isinstance(p, dict) and _num(p.get("tramos_ia")) > 0:
                tramos_ia += int(_num(p.get("tramos_ia")))
                for clave in errores:
                    errores[clave] += int(_num(p.get(clave)))
                tramos_mal += int(sum(_num(p.get(clave)) for clave in errores))
                con_precision += 1
            for corr in d.get("correcciones") or []:
                if isinstance(corr, dict) and corr.get("reason"):
                    motivos[str(corr["reason"])] += 1
            costo = d.get("costo")
            if isinstance(costo, dict) and costo.get("total_usd") is not None:
                costos.append(_num(costo["total_usd"]))
            t = d.get("tiempos") or {}
            s = _segundos(t.get("creado"), t.get("primer_pdf"))
            if s is not None:
                tiempos.append(s)
            av = d.get("alertas_vigia")
            alertas.append(_num(av.get("n")) if isinstance(av, dict) else 0.0)
        motivos_total.update(motivos)
        pct = round(100 * tramos_mal / tramos_ia, 2) if tramos_ia else None
        valido = len(datos_mes) >= min_por_mes and pct is not None
        lectura = round(costo_origen[k].get("lectura_plano", 0.0), 4)
        filas.append({
            "mes": k,
            "casos": len(datos_mes),
            "casos_acumulados": acumulado,
            "tramos_ia": tramos_ia,
            "tramos_corregidos": tramos_mal,
            **errores,
            "pct_corregido": pct,
            "mes_valido": valido,
            "motivos": dict(motivos.most_common()),
            "costo_ia_usd": round(costo_mes[k], 4),
            "costo_por_origen": {o: round(v, 4) for o, v in sorted(costo_origen[k].items())},
            "costo_lectura_plano_usd": lectura,
            "costo_mediana_por_presupuesto_usd": _mediana(costos, 4),
            "mediana_minutos_hasta_pdf": (round(median(tiempos) / 60, 1) if tiempos else None),
            "alertas_vigia_promedio": (round(sum(alertas) / len(alertas), 2) if alertas else None),
        })

    # ── cada paso de la lectura de planos en la ventana: llamadas, fallas y cuánto tarda ──
    etapas = []
    for nombre, filas_etapa in sorted(por_etapa.items()):
        fallas = Counter(str(u["fallo"]) for u in filas_etapa if u.get("fallo"))
        tiempos_etapa = [_num(u["duracion_ms"]) / 1000 for u in filas_etapa if u.get("duracion_ms") is not None]
        etapas.append({
            "etapa": nombre,
            "llamadas": len(filas_etapa),
            "fallas": dict(fallas.most_common()),
            "segundos_mediana": _mediana(tiempos_etapa, 1),
            "segundos_max": round(max(tiempos_etapa), 1) if tiempos_etapa else None,
            "costo_usd": round(sum(_num(u.get("cost_usd")) for u in filas_etapa), 4),
        })
    costo_total_origen: Counter = Counter()
    for por_origen in costo_origen.values():
        costo_total_origen.update(por_origen)

    # ── veredicto ──
    total_casos = acumulado
    c1 = total_casos >= casos_minimos
    validos = [f for f in filas if f["mes_valido"]]
    ventana = validos[-meses_estancado:]
    if len(ventana) < meses_estancado:
        c2a, d2a = False, (f"Hay {len(validos)} mes(es) con al menos {min_por_mes} casos y hacen falta {meses_estancado} "
                           f"para saber si la IA sigue mejorando.")
    else:
        mejora = round(ventana[0]["pct_corregido"] - ventana[-1]["pct_corregido"], 2)
        c2a = mejora <= mejora_min
        d2a = (f"Piezas corregidas: {_pct(ventana[0]['pct_corregido'])} en {ventana[0]['mes']} y {_pct(ventana[-1]['pct_corregido'])} "
               f"en {ventana[-1]['mes']}: bajó {str(mejora).replace('.', ',')} puntos (se considera estancado si bajó {str(mejora_min).replace('.', ',')} o menos).")
    ultimos2 = filas[-2:]
    umbral = round(factor * hosting, 2)
    c2b = len(ultimos2) == 2 and all(f["costo_lectura_plano_usd"] >= umbral for f in ultimos2)
    d2b = ("Leer planos costó " + " y ".join(f"{f['costo_lectura_plano_usd']:.2f} USD en {f['mes']}" for f in ultimos2)
           + f"; tendría que costar {umbral:.2f} USD o más (dos meses seguidos).")
    condiciones = [
        {"nombre": "Casos verificados", "cumplida": c1,
         "detalle": f"Hay {total_casos} presupuestos verificados y hacen falta {casos_minimos}."},
        {"nombre": "La IA dejó de mejorar", "cumplida": c2a, "detalle": d2a},
        {"nombre": "Leer planos sale caro", "cumplida": c2b, "detalle": d2b},
    ]
    return {
        "meses": filas,
        "motivos_total": dict(motivos_total.most_common()),
        "etapas": etapas,
        "costo_por_origen_total": {o: round(v, 4) for o, v in costo_total_origen.most_common()},
        "costo_hosting_mensual_usd": hosting,
        "casos_verificados": total_casos,
        "umbrales": {"casos_minimos": casos_minimos, "casos_min_por_mes": min_por_mes, "meses_estancado": meses_estancado,
                     "mejora_minima_pp": mejora_min, "factor_costo": factor},
        "veredicto": {"conviene": bool(c1 and (c2a or c2b)), "condiciones": condiciones},
    }


async def leer_y_calcular(db, meses: int = 6, ahora: datetime | None = None) -> dict:
    """Lee `casos_ia` y `token_usage` y arma las métricas con los umbrales vigentes."""
    from sqlalchemy import select

    from app.core import company_config
    from app.models.caso_ia import CasoIA
    from app.models.usage import TokenUsage

    ahora = ahora or datetime.now(timezone.utc)
    casos = [{"estado": e, "creado": c, "datos": d} for e, c, d in
             (await db.execute(select(CasoIA.estado, CasoIA.creado, CasoIA.datos))).all()]
    desde = _a_datetime(f"{_meses_hasta(ahora, meses)[0]}-01T00:00:00-03:00")
    usos = [{"created_at": c, "origen": o, "cost_usd": u, "etapa": e, "duracion_ms": ms, "fallo": f} for c, o, u, e, ms, f in
            (await db.execute(select(TokenUsage.created_at, TokenUsage.origen, TokenUsage.cost_usd,
                                     TokenUsage.etapa, TokenUsage.duracion_ms, TokenUsage.fallo)
                              .where(TokenUsage.created_at >= desde.replace(tzinfo=None)))).all()]
    config = {
        "casos_minimos": company_config.modelo_propio_casos_minimos(),
        "meses_estancado": company_config.modelo_propio_meses_estancado(),
        "mejora_minima_pp": company_config.modelo_propio_mejora_minima_pp(),
        "casos_min_por_mes": company_config.modelo_propio_casos_min_por_mes(),
        "costo_hosting_mensual_usd": company_config.modelo_propio_costo_hosting_mensual_usd(),
        "factor_costo": company_config.modelo_propio_factor_costo(),
    }
    return calcular_metricas(casos, usos, config, ahora, meses)
