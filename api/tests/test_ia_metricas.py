"""Datos de la IA (PR 11): métricas por mes y veredicto «¿conviene un modelo propio?». Función pura + endpoint."""
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.caso_ia import CasoIA
from app.models.usage import TokenUsage
from app.modules.quote_engine.ia_metricas import calcular_metricas

AHORA = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
CFG = {"casos_minimos": 400, "meses_estancado": 3, "mejora_minima_pp": 2, "casos_min_por_mes": 20,
       "costo_hosting_mensual_usd": 300, "factor_costo": 1.5}


def caso(mes, *, tramos=10, corr=0, inv=0, falt=0, costo=1.0, minutos=10, alertas=0, motivos=(), estado="verificado"):
    creado = f"{mes}-10T12:00:00+00:00"
    pdf = f"{mes}-10T{12 + minutos // 60:02d}:{minutos % 60:02d}:00+00:00"
    return {"estado": estado, "creado": creado, "datos": {
        "precision": {"tramos_ia": tramos, "corregidas": corr, "inventadas": inv, "faltantes": falt},
        "correcciones": [{"action": "edit", "reason": r} for r in motivos],
        "costo": {"total_usd": costo, "por_origen": {}},
        "tiempos": {"creado": creado, "contexto_confirmado": None, "primer_pdf": pdf},
        "alertas_vigia": {"n": alertas} if alertas else None,
    }}


def uso(mes, origen, usd):
    return {"created_at": datetime.fromisoformat(f"{mes}-05T15:00:00+00:00"), "origen": origen, "cost_usd": usd}


def mes(res, clave):
    return next(m for m in res["meses"] if m["mes"] == clave)


def test_tres_meses_sembrados_porcentajes_y_medianas_cierran():
    casos = [
        caso("2026-10", corr=1, inv=1, costo=1.0, minutos=10, alertas=2, motivos=["medida_mal_leida", "pieza_inventada"]),
        caso("2026-10", falt=2, costo=3.0, minutos=20, motivos=["medida_mal_leida"]),
        caso("2026-11", corr=3, costo=2.0, minutos=30),
        caso("2026-12", costo=5.0, minutos=40, alertas=1),
        caso("2026-12", estado="parcial"),   # no cuenta
    ]
    usos = [uso("2026-10", "agente", 4.0), uso("2026-10", "lectura_plano", 6.0), uso("2026-11", None, 1.5)]
    r = calcular_metricas(casos, usos, CFG, AHORA, meses=3)
    assert [m["mes"] for m in r["meses"]] == ["2026-10", "2026-11", "2026-12"]
    octubre = mes(r, "2026-10")
    assert octubre["casos"] == 2 and octubre["casos_acumulados"] == 2
    assert octubre["pct_corregido"] == 20.0                       # (1+1+2)/(10+10)
    assert octubre["motivos"] == {"medida_mal_leida": 2, "pieza_inventada": 1}
    assert octubre["costo_mediana_por_presupuesto_usd"] == 2.0     # mediana de 1 y 3
    assert octubre["mediana_minutos_hasta_pdf"] == 15.0
    assert octubre["alertas_vigia_promedio"] == 1.0                # (2 + 0) / 2
    assert octubre["costo_ia_usd"] == 10.0 and octubre["costo_por_origen"] == {"agente": 4.0, "lectura_plano": 6.0}
    assert octubre["costo_lectura_plano_usd"] == 6.0
    assert mes(r, "2026-11")["pct_corregido"] == 30.0 and mes(r, "2026-11")["casos_acumulados"] == 3
    assert mes(r, "2026-11")["costo_por_origen"] == {"agente": 1.5}   # origen NULL = agente
    diciembre = mes(r, "2026-12")
    assert diciembre["pct_corregido"] == 0.0 and diciembre["casos"] == 1 and diciembre["casos_acumulados"] == 4
    assert r["casos_verificados"] == 4
    assert r["motivos_total"] == {"medida_mal_leida": 2, "pieza_inventada": 1}
    assert all(not m["mes_valido"] for m in r["meses"])            # ninguno llega a 20 casos


def test_los_casos_anteriores_a_la_ventana_suman_al_acumulado():
    r = calcular_metricas([caso("2026-01"), caso("2026-12")], [], CFG, AHORA, meses=2)
    assert mes(r, "2026-12")["casos_acumulados"] == 2 and mes(r, "2026-12")["casos"] == 1


def _con_casos(n):
    # costo de leer planos altísimo los dos últimos meses: la única condición que se mueve es la cantidad de casos
    casos = [caso("2026-12") for _ in range(n)]
    usos = [uso("2026-11", "lectura_plano", 500.0), uso("2026-12", "lectura_plano", 500.0)]
    return casos, usos


def test_el_veredicto_cambia_exactamente_en_el_borde_399_vs_400():
    casos, usos = _con_casos(399)
    r = calcular_metricas(casos, usos, CFG, AHORA, meses=3)
    cond = {c["nombre"]: c for c in r["veredicto"]["condiciones"]}
    assert cond["Leer planos sale caro"]["cumplida"] is True
    assert cond["Casos verificados"]["cumplida"] is False and r["veredicto"]["conviene"] is False
    casos, usos = _con_casos(400)
    r = calcular_metricas(casos, usos, CFG, AHORA, meses=3)
    assert r["veredicto"]["conviene"] is True


def _serie_pct(porcentajes, casos_por_mes):
    """Un caso 'tipo' por mes con ese % corregido (de 100 tramos) y casos_por_mes casos."""
    casos = []
    for clave, pct, n in zip(("2026-10", "2026-11", "2026-12"), porcentajes, casos_por_mes):
        casos += [caso(clave, tramos=100, corr=pct) for _ in range(n)]
    return casos


def _cond(r, nombre):
    return next(c for c in r["veredicto"]["condiciones"] if c["nombre"] == nombre)


def test_estancado_en_el_borde_de_la_mejora_minima():
    cfg = {**CFG, "casos_minimos": 1}
    r = calcular_metricas(_serie_pct([30, 29, 28], [20, 20, 20]), [], cfg, AHORA, meses=3)
    assert _cond(r, "La IA dejó de mejorar")["cumplida"] is True and r["veredicto"]["conviene"] is True   # bajó 2 puntos justo
    r = calcular_metricas(_serie_pct([30, 28, 27], [20, 20, 20]), [], cfg, AHORA, meses=3)
    assert _cond(r, "La IA dejó de mejorar")["cumplida"] is False and r["veredicto"]["conviene"] is False  # bajó 3


def test_estancado_exige_el_minimo_de_casos_por_mes():
    cfg = {**CFG, "casos_minimos": 1}
    # mismo % estancado, pero un mes tiene 19 casos: solo hay 2 meses válidos, no alcanza para decirlo
    r = calcular_metricas(_serie_pct([30, 30, 30], [20, 19, 20]), [], cfg, AHORA, meses=3)
    assert [m["mes_valido"] for m in r["meses"]] == [True, False, True]
    assert _cond(r, "La IA dejó de mejorar")["cumplida"] is False and r["veredicto"]["conviene"] is False
    r = calcular_metricas(_serie_pct([30, 30, 30], [20, 20, 20]), [], cfg, AHORA, meses=3)
    assert _cond(r, "La IA dejó de mejorar")["cumplida"] is True


def test_costo_de_leer_planos_contra_hosting_dos_meses_seguidos():
    cfg = {**CFG, "casos_minimos": 1}
    casos = [caso("2026-12")]
    umbral = 450.0   # 1,5 x 300
    r = calcular_metricas(casos, [uso("2026-11", "lectura_plano", umbral), uso("2026-12", "lectura_plano", umbral)], cfg, AHORA, meses=3)
    assert _cond(r, "Leer planos sale caro")["cumplida"] is True and r["veredicto"]["conviene"] is True
    r = calcular_metricas(casos, [uso("2026-11", "lectura_plano", umbral - 0.01), uso("2026-12", "lectura_plano", umbral)], cfg, AHORA, meses=3)
    assert _cond(r, "Leer planos sale caro")["cumplida"] is False and r["veredicto"]["conviene"] is False
    # un solo mes alto (el anterior bajo) no alcanza, y otros orígenes no cuentan
    r = calcular_metricas(casos, [uso("2026-11", "agente", 9999.0), uso("2026-12", "lectura_plano", 9999.0)], cfg, AHORA, meses=3)
    assert _cond(r, "Leer planos sale caro")["cumplida"] is False


def test_sin_datos_no_conviene_y_no_rompe():
    r = calcular_metricas([], [], CFG, AHORA, meses=6)
    assert len(r["meses"]) == 6 and r["veredicto"]["conviene"] is False and r["casos_verificados"] == 0
    assert all(m["pct_corregido"] is None and m["costo_mediana_por_presupuesto_usd"] is None for m in r["meses"])


@pytest.mark.asyncio
async def test_endpoint_lee_casos_y_uso_de_la_base(client, db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    ahora = datetime.now(timezone.utc)
    clave = f"{ahora.year:04d}-{ahora.month:02d}"
    async with factory() as s:
        c = caso(clave, tramos=10, corr=2, motivos=["medida_mal_leida"])
        s.add(CasoIA(quote_id="Q-1", estado="verificado", datos=c["datos"]))
        s.add(CasoIA(quote_id="Q-2", estado="parcial", datos={}))
        s.add(TokenUsage(quote_id="Q-1", cost_usd=1.25, origen="lectura_plano", created_at=ahora))
        await s.commit()
    r = await client.get("/api/admin/ia-metricas?meses=2")
    assert r.status_code == 200, r.text
    d = r.json()
    ultimo = d["meses"][-1]
    assert len(d["meses"]) == 2 and ultimo["casos"] == 1 and ultimo["pct_corregido"] == 20.0
    assert ultimo["costo_lectura_plano_usd"] == 1.25 and d["veredicto"]["conviene"] is False
    assert d["umbrales"]["casos_minimos"] == 400


@pytest.mark.asyncio
async def test_endpoint_pide_sesion(client_no_auth):
    r = await client_no_auth.get("/api/admin/ia-metricas")
    assert r.status_code in (401, 403)
