"""Cada lectura de plano anota cuánto tardó y si falló; las métricas lo separan por paso."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.modules.quote_engine.ia_metricas import calcular_metricas
from app.modules.usage import registro

CONFIG = {"casos_minimos": 1, "meses_estancado": 2, "mejora_minima_pp": 1, "casos_min_por_mes": 1,
          "costo_hosting_mensual_usd": 100, "factor_costo": 2}


@pytest.fixture
def anotado(monkeypatch):
    filas = []

    async def anotar(quote_id, modelo, usage, origen, **kw):
        filas.append({"usage": usage, "origen": origen, **kw})

    monkeypatch.setattr(registro, "registrar_uso", anotar)
    return filas


async def _devuelve(valor):
    return valor


async def _falla(error):
    raise error


@pytest.mark.asyncio
async def test_anota_duracion_y_devuelve_la_respuesta_igual(anotado):
    respuesta = SimpleNamespace(usage="u", stop_reason="end_turn")
    assert await registro.medir("transcribir", "claude-sonnet-5-5", _devuelve(respuesta)) is respuesta
    assert anotado[0]["etapa"] == "transcribir" and anotado[0]["fallo"] is None and anotado[0]["duracion_ms"] >= 0
    await registro.medir("lector", "m", _devuelve(SimpleNamespace(usage="u", stop_reason="max_tokens")))
    assert anotado[1]["fallo"] == "cortada"


@pytest.mark.asyncio
@pytest.mark.parametrize("error,motivo", [(asyncio.TimeoutError(), "tiempo_agotado"), (RuntimeError("500"), "error")])
async def test_una_falla_se_anota_y_sigue_siendo_la_misma(anotado, error, motivo):
    with pytest.raises(type(error)):
        await registro.medir("recortes", "m", _falla(error))
    assert anotado == [{"usage": None, "origen": "lectura_plano", "etapa": "recortes",
                        "duracion_ms": anotado[0]["duracion_ms"], "fallo": motivo}]


def test_las_metricas_separan_pasos_y_tipos_de_error():
    ahora = datetime(2026, 12, 28, tzinfo=timezone.utc)
    uso = {"created_at": ahora, "origen": "lectura_plano", "cost_usd": 0.02, "etapa": "transcribir"}
    usos = [{**uso, "duracion_ms": 4000}, {**uso, "duracion_ms": 10000, "fallo": "tiempo_agotado", "cost_usd": 0},
            {**uso, "duracion_ms": 6000},
            {"created_at": ahora, "origen": "agente", "cost_usd": 1.0, "etapa": None}]
    casos = [{"estado": "verificado", "creado": ahora,
              "datos": {"precision": {"tramos_ia": 10, "corregidas": 2, "inventadas": 1, "faltantes": 3}}}]
    out = calcular_metricas(casos, usos, CONFIG, ahora)
    assert out["etapas"] == [{"etapa": "transcribir", "llamadas": 3, "fallas": {"tiempo_agotado": 1},
                              "segundos_mediana": 6.0, "segundos_max": 10.0, "costo_usd": 0.04}]
    mes = out["meses"][-1]
    assert (mes["corregidas"], mes["inventadas"], mes["faltantes"], mes["tramos_corregidos"]) == (2, 1, 3, 6)
    assert out["costo_por_origen_total"] == {"agente": 1.0, "lectura_plano": 0.04}
