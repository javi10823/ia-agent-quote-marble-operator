"""Calibración del vigía: qué rangos de m² por ambiente sugieren los presupuestos buenos del taller.

Solo SUGIERE: nada se guarda ni se aplica solo. Los rangos se editan a mano en Configuración.

- `calcular_calibracion` es pura (sin base): recibe los m² de cada presupuesto por ambiente y los rangos actuales.
- `m2_por_ambiente_de_presupuestos` usa LA MISMA `metricas_despiece` que el vigía (m² sin zócalos), para que lo que
  se calibra sea exactamente lo que después se avisa.
- `GET /api/admin/vigia/calibracion?meses=12` (con la sesión del operador, como el resto de `/api/admin`).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Iterable

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import company_config
from app.core.database import get_db
from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.context_requirements import ambientes_config
from app.modules.quote_engine.vigia import metricas_despiece

router = APIRouter(tags=["vigia"])

MIN_PRESUPUESTOS = 30     # con menos, no se sugiere ningún cambio
P_BAJO, P_ALTO = 2.0, 98.0
META_PCT_CON_AVISO = 5.0  # la meta del plan: 5 % o menos de los presupuestos buenos con aviso


def percentil(ordenados: list[float], p: float) -> float:
    """Percentil `p` (0-100) con interpolación lineal sobre una lista ya ordenada."""
    if not ordenados:
        raise ValueError("lista vacía")
    if len(ordenados) == 1:
        return ordenados[0]
    pos = (len(ordenados) - 1) * p / 100.0
    bajo = math.floor(pos)
    alto = min(bajo + 1, len(ordenados) - 1)
    return ordenados[bajo] + (ordenados[alto] - ordenados[bajo]) * (pos - bajo)


def redondear_decima(x: float) -> float:
    """Redondea a 0,10 (la mitad hacia arriba)."""
    return round(math.floor(x * 10 + 0.5 + 1e-9) / 10, 1)


def m2_por_ambiente_de_presupuestos(dual_reads: Iterable[dict | None]) -> dict[str, list[float]]:
    """{ambiente: [m² de cada presupuesto que lo tiene]} con `metricas_despiece` (largo × ancho × cantidad, sin zócalos)."""
    out: dict[str, list[float]] = {}
    for dr in dual_reads:
        for amb, m2 in metricas_despiece(dr)["m2_por_ambiente"].items():
            if m2 > 0:
                out.setdefault(amb, []).append(m2)
    return out


def _fuera(m2: float, mn: float, mx: float) -> bool:
    v = round(m2, 6)   # igual que el vigía
    return v < mn or v > mx


def calcular_calibracion(
    muestras: dict[str, list[float]],
    rangos_actuales: dict[str, tuple[float, float, float] | None],
    minimo: int = MIN_PRESUPUESTOS,
) -> list[dict]:
    """Una fila por ambiente con rango actual (más los que tengan datos). Pura.

    {ambiente, n, p2, p50, p98, maximo, rango_actual: {m2_min, m2_max} | None,
     rango_sugerido: {m2_min, m2_max} | None, pct_con_aviso_hoy: % | None, pocos_datos}
    Con n < minimo: pocos_datos=True y no hay rango sugerido. Sin rango actual: no hay % con aviso.
    """
    filas: list[dict] = []
    claves = list(rangos_actuales.keys()) + [k for k in muestras if k not in rangos_actuales]
    for amb in claves:
        rango = rangos_actuales.get(amb)
        if rango is None:
            continue   # sin regla en Configuración no hay nada que ajustar
        vals = sorted(muestras.get(amb, []))
        n = len(vals)
        fila: dict = {
            "ambiente": amb, "n": n, "p2": None, "p50": None, "p98": None, "maximo": None,
            "rango_actual": {"m2_min": rango[0], "m2_max": rango[1]},
            "rango_sugerido": None, "pct_con_aviso_hoy": None, "pocos_datos": n < minimo,
        }
        if n:
            fila.update(
                p2=round(percentil(vals, P_BAJO), 2), p50=round(percentil(vals, 50), 2),
                p98=round(percentil(vals, P_ALTO), 2), maximo=round(vals[-1], 2),
                pct_con_aviso_hoy=round(100.0 * sum(_fuera(v, rango[0], rango[1]) for v in vals) / n, 1),
            )
        if n >= minimo:
            sug_min = redondear_decima(percentil(vals, P_BAJO))
            sug_max = redondear_decima(percentil(vals, P_ALTO))
            if sug_max > sug_min:
                fila["rango_sugerido"] = {"m2_min": sug_min, "m2_max": sug_max}
        filas.append(fila)
    return filas


def rangos_actuales_de_config() -> dict[str, tuple[float, float, float] | None]:
    return {k: company_config.rango_ambiente(k) for k in ambientes_config()}


def _etiqueta(clave: str) -> str:
    return str((ambientes_config().get(clave) or {}).get("etiqueta") or clave)


@router.get("/admin/vigia/calibracion", summary="Lo que dicen los presupuestos buenos sobre los rangos del vigía (solo sugiere)")
async def vigia_calibracion(meses: int = Query(12, ge=1, le=60), db: AsyncSession = Depends(get_db)) -> dict:
    desde = datetime.now(timezone.utc) - timedelta(days=round(meses * 30.4375))
    res = await db.execute(
        select(Quote.quote_breakdown, Quote.is_building).where(
            Quote.status.in_([QuoteStatus.VALIDATED, QuoteStatus.SENT]),
            Quote.created_at >= desde,
        )
    )
    dual_reads: list[dict | None] = []
    for breakdown, es_edificio in res.all():
        bd = breakdown if isinstance(breakdown, dict) else {}
        if es_edificio or str(bd.get("tipo_obra") or "").lower() == "edificio":
            continue   # los edificios no llevan aviso de m² por ambiente
        dual_reads.append(bd.get("dual_read_result"))
    filas = calcular_calibracion(m2_por_ambiente_de_presupuestos(dual_reads), rangos_actuales_de_config())
    for f in filas:
        f["etiqueta"] = _etiqueta(f["ambiente"])
    return {"meses": meses, "presupuestos": len(dual_reads), "minimo": MIN_PRESUPUESTOS,
            "meta_pct_con_aviso": META_PCT_CON_AVISO, "ambientes": filas}
