"""Calibración del vigía: p2/p98 por ambiente con los presupuestos buenos; solo sugiere."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.analytics.vigia_calibracion import (
    calcular_calibracion,
    m2_por_ambiente_de_presupuestos,
    percentil,
    redondear_decima,
)
from app.modules.quote_engine.vigia import metricas_despiece

RANGOS = {"cocina": (1.5, 8.0, 5.5), "bano": (0.2, 2.5, 2.2)}


def _dual(m2: float, tipo: str = "cocina", zocalo_ml: float | None = None) -> dict:
    tramo = {"id": "t1", "descripcion": "Mesada", "largo_m": {"valor": m2}, "ancho_m": {"valor": 1.0},
             "zocalos": [], "frentin": [], "regrueso": []}
    if zocalo_ml:
        tramo["zocalos"] = [{"ml": zocalo_ml, "alto_m": 0.05}]
    return {"sectores": [{"id": "s1", "tipo": tipo, "tramos": [tramo]}]}


def _veinte_cocinas() -> list[float]:
    return [2 + 4 * i / 19 for i in range(20)]   # de 2 a 6 m², parejo


def test_percentil_y_redondeo():
    assert percentil([1.0, 2.0, 3.0], 50) == 2.0
    assert percentil([5.0], 98) == 5.0
    assert redondear_decima(2.05) == 2.1 and redondear_decima(5.92) == 5.9 and redondear_decima(2.08) == 2.1


def test_20_cocinas_dan_p2_p98_pero_pocos_datos_y_sin_sugerencia():
    muestras = m2_por_ambiente_de_presupuestos([_dual(m) for m in _veinte_cocinas()])
    f = next(x for x in calcular_calibracion(muestras, RANGOS) if x["ambiente"] == "cocina")
    assert f["n"] == 20
    assert f["p2"] == 2.08 and f["p98"] == 5.92 and f["maximo"] == 6.0
    assert f["pocos_datos"] is True
    assert f["rango_sugerido"] is None
    assert f["pct_con_aviso_hoy"] == 0.0   # todas entran en 1,5–8


def test_30_o_mas_sugiere_rango_redondeado_y_cuenta_avisos_de_hoy():
    # 40 cocinas de 2 a 6 m² + 2 de 9 m² (fuera del máximo actual de 8)
    ms = [2 + 4 * i / 39 for i in range(40)] + [9.0, 9.0]
    muestras = m2_por_ambiente_de_presupuestos([_dual(m) for m in ms])
    f = next(x for x in calcular_calibracion(muestras, RANGOS) if x["ambiente"] == "cocina")
    assert f["n"] == 42 and f["pocos_datos"] is False
    # p2 = 2,084 → 2,1. Los dos de 9 m² son el 4,8 % de 42, más del 2 % de arriba: el p98 llega a 9,0
    assert f["rango_sugerido"] == {"m2_min": 2.1, "m2_max": 9.0}
    assert f["pct_con_aviso_hoy"] == round(100 * 2 / 42, 1)


def test_ambiente_sin_datos_aparece_con_n_cero_y_sin_regla_no_aparece():
    muestras = {"cocina": [3.0], "balcon": [1.0] * 40}
    filas = calcular_calibracion(muestras, {**RANGOS, "balcon": None})
    assert {f["ambiente"] for f in filas} == {"cocina", "bano"}
    bano = next(f for f in filas if f["ambiente"] == "bano")
    assert bano["n"] == 0 and bano["pocos_datos"] and bano["p50"] is None and bano["pct_con_aviso_hoy"] is None


def test_el_m2_es_el_de_metricas_despiece_sin_zocalos():
    dr = _dual(3.0, zocalo_ml=10.0)   # un zócalo de 10 ml × 5 cm = 0,5 m² que NO cuenta
    esperado = metricas_despiece(dr)["m2_por_ambiente"]["cocina"]
    assert esperado == 3.0
    assert m2_por_ambiente_de_presupuestos([dr])["cocina"] == [esperado]


def test_ambiente_se_tipifica_como_el_vigia():
    muestras = m2_por_ambiente_de_presupuestos([_dual(2.0, tipo="L"), _dual(0.8, tipo="baño")])
    assert muestras == {"cocina": [2.0], "bano": [0.8]}


async def _quote(db, m2, *, status=QuoteStatus.VALIDATED, edificio=False, hace_dias=5):
    db.add(Quote(id=str(uuid.uuid4()), client_name="C", project="P", status=status, is_building=edificio,
                 created_at=datetime.now(timezone.utc) - timedelta(days=hace_dias),
                 quote_breakdown={"dual_read_result": _dual(m2)}))


@pytest.mark.asyncio
async def test_endpoint_excluye_edificios_borradores_y_viejos(client, db_session):
    for i in range(30):
        await _quote(db_session, 2 + 4 * i / 29, status=QuoteStatus.VALIDATED if i % 2 else QuoteStatus.SENT)
    await _quote(db_session, 50.0, edificio=True)
    await _quote(db_session, 50.0, status=QuoteStatus.DRAFT)
    await _quote(db_session, 50.0, status=QuoteStatus.PENDING)
    await _quote(db_session, 50.0, hace_dias=400)
    await db_session.commit()

    r = await client.get("/api/admin/vigia/calibracion?meses=12")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["presupuestos"] == 30
    cocina = next(a for a in data["ambientes"] if a["ambiente"] == "cocina")
    assert cocina["n"] == 30 and cocina["pocos_datos"] is False
    assert cocina["maximo"] == 6.0           # ninguno de los 50 m² entró
    assert cocina["etiqueta"].lower() == "cocina"
    assert cocina["rango_sugerido"]["m2_min"] == 2.1 and cocina["rango_sugerido"]["m2_max"] == 5.9
    assert cocina["pct_con_aviso_hoy"] == 0.0

    # con 24 meses entra el viejo
    r2 = await client.get("/api/admin/vigia/calibracion?meses=24")
    assert r2.json()["presupuestos"] == 31


@pytest.mark.asyncio
async def test_endpoint_pide_sesion_y_valida_meses(client, client_no_auth):
    assert (await client_no_auth.get("/api/admin/vigia/calibracion")).status_code == 401
    assert (await client.get("/api/admin/vigia/calibracion?meses=0")).status_code == 422


@pytest.mark.asyncio
async def test_endpoint_sin_presupuestos_no_rompe(client):
    r = await client.get("/api/admin/vigia/calibracion")
    assert r.status_code == 200
    assert r.json()["presupuestos"] == 0
    assert all(a["pocos_datos"] and a["rango_sugerido"] is None for a in r.json()["ambientes"])


def test_script_del_banco_lee_m2_mesadas(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("calibrar_vigia", Path(__file__).resolve().parents[1] / "scripts" / "calibrar_vigia.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for nombre, cuerpo in [("a", '{"m2_mesadas": 2.5}'), ("b", '{"m2_mesadas": 0}'), ("c", "{}"), ("d", "no es json")]:
        (tmp_path / nombre).mkdir()
        (tmp_path / nombre / "esperado.json").write_text(cuerpo)
    assert mod.m2_del_banco(tmp_path) == [2.5]
