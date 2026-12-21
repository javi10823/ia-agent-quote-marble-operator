"""CAPA 3 — EMISIÓN por la API real (HTTP + SQLite en memoria). Modelo SIMULADO: no hay modelo, el error se inyecta
en el despiece guardado y en la entrada de calculate_quote (lo que el modelo/parser entregaría).

Corre de verdad: AgentService._execute_tool("calculate_quote") (guardado del cálculo + vigía + validador),
PATCH /status, POST /validate, GET /calculation. Falso: generate_documents/Drive (dobles que cuentan llamadas,
igual que tests/test_emision_bloqueada.py), y el origen del número (escrito a mano).
Preguntas: ¿el sistema avisa? ¿el aviso frena la emisión? ¿el despiece guardado manda sobre la entrada del modelo?
"""
from __future__ import annotations

import json
import pathlib

import pytest

from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa3_http.json"
_res: dict[str, dict] = {}


@pytest.fixture(scope="module", autouse=True)
def _guardar():
    yield
    SALIDA.write_text(json.dumps(_res, ensure_ascii=False, indent=1, default=str))


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


@pytest.fixture
def emisiones(monkeypatch):
    llamadas: list[str] = []
    from app.modules.agent.tools import document_tool, drive_tool

    async def doble_generate(quote_id, data, *a, **k):
        llamadas.append("generate_documents")
        return {"ok": True, "pdf_url": f"/files/{quote_id}.pdf", "excel_url": f"/files/{quote_id}.xlsx", "pdf_path": None, "excel_path": None}

    async def doble_drive(*a, **k):
        llamadas.append("drive")
        return {"ok": False, "error": "doble"}

    monkeypatch.setattr(document_tool, "generate_documents", doble_generate)
    for n in ("upload_to_drive", "upload_single_file_to_drive", "delete_drive_file"):
        monkeypatch.setattr(drive_tool, n, doble_drive)
    return llamadas


def _lista(largos):
    return list(largos) if isinstance(largos, (list, tuple)) else [largos]


async def _borrador(db_session, largos):
    """Despiece guardado (lo que el operador vio/confirmó): una mesada por largo, todas de 0,60 m de profundidad."""
    ts = [tramo(f"Mesada {i + 1}", l, 0.6) for i, l in enumerate(_lista(largos))]
    await guardar(db_session, [quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [sector("s1", "cocina", "Cocina", ts)])])


async def _calcular(db_session, largos):
    """Entrada de calculate_quote (lo que el modelo escribe)."""
    entrada = {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "Silestone Blanco Norte",
               "localidad": "Rosario", "pieces": [{"description": f"Mesada {i + 1}", "largo": l, "prof": 0.6} for i, l in enumerate(_lista(largos))],
               "colocacion": True, "plazo": "30 días"}
    return await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)


async def _alertas(client):
    r = await client.get("/api/quotes/raiz/calculation")
    assert r.status_code == 200, r.text
    return r.json().get("alertas") or []


async def test_C_24m_en_despiece_y_calculo_pide_confirmacion_y_no_emite(client, db_session, db_engine, emisiones, mundo):
    """Despiece guardado = 24 m y el modelo calcula con 24 m (todo coherente)."""
    await _borrador(db_session, [24.0, 1.8])
    res = await _calcular(db_session, [24.0, 1.8])
    q = await releer(db_engine, "raiz")
    bd = q.quote_breakdown
    alertas = await _alertas(client)
    r_val = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    r_gen = await client.post("/api/quotes/raiz/validate")
    _res["C_24m_http"] = {
        "calculo_ok": res.get("ok"), "validation_errors": res.get("_validation_errors"),
        "material_m2": bd.get("material_m2"), "total_usd": bd.get("total_usd"), "total_ars": bd.get("total_ars"),
        "alertas_vigia": [(a["codigo"], a["texto"]) for a in alertas],
        "vigia_marca_en_la_lista": q.vigia,
        "PATCH_status_validated": r_val.status_code, "POST_validate": r_gen.status_code,
        "generate_documents_llamado": "generate_documents" in emisiones,
        "severidades": {a["codigo"]: a["severidad"] for a in alertas},
    }
    assert alertas, "el vigía avisa (medida rara)"
    assert {"LARGO_PIEZA", "PLACA", "AMBIENTE_M2"} <= {a["codigo"] for a in alertas}
    # DESPUÉS de la rama feat/emision-anomalias-confirmar: LARGO_PIEZA/PLACA son «confirmar» → no se emite sin confirmación
    assert r_val.status_code == 422 and r_gen.status_code == 422 and "generate_documents" not in emisiones
    claves = [a["clave"] for a in alertas if a["severidad"] == "confirmar"]
    assert sorted(a["codigo"] for a in alertas if a["severidad"] == "confirmar") == ["LARGO_PIEZA", "PLACA"]
    assert (await client.post("/api/quotes/raiz/anomalias/confirmar", json={"claves": claves})).status_code == 200
    assert (await client.patch("/api/quotes/raiz/status", json={"status": "validated"})).status_code == 200


async def test_C2_24m_en_la_entrada_del_modelo_pero_despiece_confirmado_2_40(client, db_session, db_engine, emisiones, mundo):
    """El operador confirmó 2,40 en el despiece; el modelo llama a calculate_quote con 24. ¿Manda el despiece?"""
    await _borrador(db_session, [2.40, 1.8])
    res = await _calcular(db_session, [24.0, 1.8])
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    _res["C2_modelo_24_despiece_2.40"] = {"material_m2": bd.get("material_m2"), "total_usd": bd.get("total_usd"),
                                          "piezas": [(p["description"], p["largo"], p["dim2"]) for p in bd.get("piece_details", [])],
                                          "validation_errors": res.get("_validation_errors"), "calc_warnings": res.get("warnings")}


async def test_control_falso_positivo_mesada_unica_normal_dispara_aviso(client, db_session, db_engine, emisiones, mundo):
    """Una mesada de 2,40 × 0,60 SOLA (1,44 m²) es plausible, pero el rango de 'cocina' arranca en 1,5 m²: aviso espurio."""
    await _borrador(db_session, 2.40)
    await _calcular(db_session, 2.40)
    alertas = await _alertas(client)
    _res["CONTROL_mesada_unica_FALSO_POSITIVO"] = {"alertas": [(a["codigo"], a["texto"]) for a in alertas]}
    assert [a["codigo"] for a in alertas] == ["AMBIENTE_M2"]


async def test_control_cocina_tipica_sin_alertas_y_emite(client, db_session, db_engine, emisiones, mundo):
    await _borrador(db_session, [2.40, 1.8])
    await _calcular(db_session, [2.40, 1.8])
    alertas = await _alertas(client)
    r = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    _res["CONTROL_cocina_tipica_2.40+1.80"] = {"alertas": alertas, "PATCH_status_validated": r.status_code}
    assert alertas == [] and r.status_code == 200


async def test_D_220_en_vez_de_240_ni_avisa_ni_frena(client, db_session, db_engine, emisiones, mundo):
    await _borrador(db_session, [2.20, 1.8])
    await _calcular(db_session, [2.20, 1.8])
    alertas = await _alertas(client)
    r = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    _res["D_2.20_http"] = {"alertas": alertas, "PATCH_status_validated": r.status_code}
    assert alertas == [] and r.status_code == 200


@pytest.mark.parametrize("etiqueta,largo", [("E_240_cm_como_m", 240.0), ("E_2400_mm_como_m", 2400.0)])
async def test_E_unidades_piden_confirmacion(client, db_session, db_engine, emisiones, mundo, etiqueta, largo):
    await _borrador(db_session, [largo, 1.8])
    await _calcular(db_session, [largo, 1.8])
    alertas = await _alertas(client)
    r = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    _res[etiqueta + "_http"] = {"alertas": [(a["codigo"]) for a in alertas], "PATCH_status_validated": r.status_code}
    assert r.status_code == 422  # DESPUÉS: LARGO_PIEZA/PLACA piden confirmación
