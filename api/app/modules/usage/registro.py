"""Registro del costo de las llamadas a la IA (tabla token_usage).

Antes solo se anotaba el ciclo del agente; las lecturas de plano, el brief, el mail, etc. no dejaban
rastro. `registrar_uso` anota una fila por llamada, con su propia sesión de base, y nunca rompe al
que la llama: si la base falla, se loguea y se sigue.

El tope mensual solo suma `origen = 'agente'` (o NULL, filas viejas): así sigue contando lo mismo que
antes. Las demás filas son para ver cuánto cuesta cada parte del sistema.
"""
import asyncio
import logging
import re
import time
from contextvars import ContextVar

logger = logging.getLogger(__name__)

# USD por millón de tokens: (entrada, salida, lectura de caché, escritura de caché de 5 minutos).
# Fuente: https://platform.claude.com/docs/en/about-claude/pricing (26/12/2026).
# Por familia: los precios hasta 4.6. Un modelo que no está en ninguna tabla cae acá, el precio
# más alto de su familia, así el tope mensual nunca cuenta de menos.
_PRECIOS_USD = {
    "opus": (5.0, 25.0, 0.50, 6.25),
    "sonnet": (3.0, 15.0, 0.30, 3.75),
    "haiku": (1.0, 5.0, 0.10, 1.25),
}
# Los 5.x que se cobran distinto que su familia, por (familia, versión).
_PRECIOS_USD_VERSION = {
    ("opus", "5-5"): (4.0, 20.0, 0.20, 5.0),
    ("opus", "5-6"): (4.0, 20.0, 0.20, 5.0),
    ("sonnet", "5"): (2.0, 10.0, 0.20, 2.50),
    ("sonnet", "5-5"): (2.0, 10.0, 0.10, 2.50),
    ("sonnet", "5-6"): (2.0, 10.0, 0.10, 2.50),
    ("haiku", "5-5"): (0.10, 0.50, 0.01, 0.125),
}
# Haiku 5.5 cobra más caro el pedido cuya entrada (con caché) pasa los 100.000 tokens.
_HAIKU_55_LARGO = (0.50, 2.50, 0.05, 0.625)
_HAIKU_55_UMBRAL = 100_000

ORIGEN_AGENTE = "agente"

# Presupuesto en curso: lo fija el agente al arrancar el chat, así las lecturas de plano y demás
# (que no reciben el id) quedan atadas al presupuesto correcto. Los ContextVar viajan con las
# tareas de asyncio y con asyncio.to_thread.
quote_id_actual: ContextVar[str | None] = ContextVar("quote_id_actual", default=None)


def _costo_usd_vuelta(modelo: str, entrada: int, salida: int, cache_lectura: int, cache_escritura: int) -> float:
    """Costo real de una vuelta del loop con los precios del modelo que la corrió."""
    familia = "opus" if "opus" in (modelo or "") else "haiku" if "haiku" in (modelo or "") else "sonnet"
    # «claude-sonnet-5-5» → "5-5"; una fecha al final no es parte de la versión.
    m = re.search(rf"{familia}-(\d{{1,2}}(?:-\d{{1,2}})?)(?!\d)", modelo or "")
    version = m.group(1) if m else ""
    precios = _PRECIOS_USD_VERSION.get((familia, version), _PRECIOS_USD[familia])
    if (familia, version) == ("haiku", "5-5") and entrada + cache_lectura + cache_escritura > _HAIKU_55_UMBRAL:
        precios = _HAIKU_55_LARGO
    pe, ps, pl, pw = precios
    return (entrada * pe + salida * ps + cache_lectura * pl + cache_escritura * pw) / 1_000_000


def _n(valor) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


async def registrar_uso(quote_id: str | None, modelo: str, usage, origen: str, *, etapa: str | None = None,
                        duracion_ms: int | None = None, fallo: str | None = None) -> None:
    """Anota una llamada a la IA en token_usage. Nunca lanza: ante cualquier error, loguea."""
    try:
        from app.core import database
        from app.models.usage import TokenUsage

        entrada = _n(getattr(usage, "input_tokens", 0))
        salida = _n(getattr(usage, "output_tokens", 0))
        lectura = _n(getattr(usage, "cache_read_input_tokens", 0))
        escritura = _n(getattr(usage, "cache_creation_input_tokens", 0))
        fila = TokenUsage(
            quote_id=quote_id if quote_id is not None else quote_id_actual.get(),
            input_tokens=entrada,
            output_tokens=salida,
            cache_read_tokens=lectura,
            cache_write_tokens=escritura,
            model=str(modelo or "sonnet")[:50],
            cost_usd=round(_costo_usd_vuelta(str(modelo or ""), entrada, salida, lectura, escritura), 6),
            iterations=0 if usage is None and fallo else 1,
            origen=origen,
            etapa=etapa,
            duracion_ms=duracion_ms,
            fallo=fallo,
        )
        async with database.AsyncSessionLocal() as sesion:
            sesion.add(fila)
            await sesion.commit()
    except Exception as e:  # noqa: BLE001 — registrar el costo nunca debe romper la llamada a la IA
        logger.warning(f"[usage] no se pudo registrar el costo ({origen}): {type(e).__name__}: {e}")


async def medir(etapa: str, modelo: str, llamada, origen: str = "lectura_plano"):
    """Espera una llamada a la IA y anota su costo, cuánto tardó y si falló. Devuelve la respuesta tal cual; si la
    llamada falla, la anota y relanza el mismo error."""
    inicio = time.monotonic()
    try:
        respuesta = await llamada
    except Exception as e:
        tarde = isinstance(e, asyncio.TimeoutError) or "Timeout" in type(e).__name__
        await registrar_uso(None, modelo, None, origen, etapa=etapa,
                            duracion_ms=int((time.monotonic() - inicio) * 1000),
                            fallo="tiempo_agotado" if tarde else "error")
        raise
    await registrar_uso(None, modelo, getattr(respuesta, "usage", None), origen, etapa=etapa,
                        duracion_ms=int((time.monotonic() - inicio) * 1000),
                        fallo="cortada" if getattr(respuesta, "stop_reason", None) == "max_tokens" else None)
    return respuesta
