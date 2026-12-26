"""CAPA 5 — escenarios ADICIONALES del análisis adversarial independiente (sección 3 del encargo).
Todo con código real y entradas sintéticas escritas a mano; ningún modelo."""
from __future__ import annotations

import json
import pathlib

import pytest

from app.modules.agent.agent import AgentService
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.vigia import alertas_despiece
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo

SALIDA = pathlib.Path(__file__).parent / "resultados" / "capa5_adversarial.json"
_res: dict[str, dict] = {}
BASE = {"client_name": "Cliente Prueba", "project": "Obra Prueba", "material": "Silestone Blanco Norte", "localidad": "Rosario",
        "colocacion": True, "plazo": "30 días"}


@pytest.fixture(scope="module", autouse=True)
def _guardar():
    yield
    SALIDA.write_text(json.dumps(_res, ensure_ascii=False, indent=1, default=str))


@pytest.fixture(autouse=True)
def _flete(monkeypatch):
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: str(n).lower() in ("rosario", "funes"))


def _gate(r):
    from app.modules.agent.router import _errores_para_emitir
    from app.modules.agent.tools.validation_tool import validate_despiece
    return {"calc_ok": r.get("ok"), "calc_error": r.get("error"), "material_m2": r.get("material_m2"), "total_usd": r.get("total_usd"),
            "total_ars": r.get("total_ars"), "errores_de_emision": _errores_para_emitir(dict(r)) if r.get("ok") else None,
            "avisos_validador": validate_despiece(dict(r)).warnings if r.get("ok") else None}


# ── 5a: cantidades y signos raros con aritmética coherente ──
@pytest.mark.parametrize("etiqueta,pieza", [
    ("5a_largo_negativo", {"description": "Mesada", "largo": -2.40, "prof": 0.60}),
    ("5a_cantidad_100", {"description": "Mesada", "largo": 2.40, "prof": 0.60, "quantity": 100}),
    ("5a_prof_6_metros", {"description": "Mesada", "largo": 2.40, "prof": 6.0}),
    ("5a_largo_cero", {"description": "Mesada", "largo": 0, "prof": 0.60}),
])
def test_5a_entradas_raras_del_calculador(mundo, etiqueta, pieza):
    from app.modules.quote_engine.calculator import calculate_quote
    try:
        r = calculate_quote({**BASE, "pieces": [pieza]})
        _res[etiqueta] = _gate(r)
    except Exception as e:  # noqa: BLE001
        _res[etiqueta] = {"excepcion": f"{type(e).__name__}: {e}"}


def test_5a_largo_como_texto_con_coma(mundo):
    from app.modules.quote_engine.calculator import calculate_quote
    try:
        r = calculate_quote({**BASE, "pieces": [{"description": "Mesada", "largo": "2,40", "prof": 0.60}]})
        _res["5a_largo_string_2,40"] = _gate(r)
    except Exception as e:  # noqa: BLE001
        _res["5a_largo_string_2,40"] = {"excepcion": f"{type(e).__name__}: {e}"}


# ── 5b: el vigía sólo mira ambientes con rango ──
def test_5b_vigia_ambiente_sin_rango_no_avisa_largo():
    def dual(tipo):
        return {"sectores": [{"tipo": tipo, "tramos": [{"id": "t1", "descripcion": "Pieza", "largo_m": {"valor": 24.0}, "ancho_m": {"valor": 0.6}}]}]}
    out = {}
    for tipo in ("cocina", "escalera", "recepcion"):
        out[tipo] = [a["codigo"] for a in alertas_despiece(dual(tipo), "SILESTONE BLANCO NORTE", False)]
    _res["5b_vigia_24m_segun_ambiente"] = out
    assert "LARGO_PIEZA" in out["cocina"]


def test_5b_vigia_edificio_se_saltea_el_m2_por_ambiente():
    dual = {"sectores": [{"tipo": "cocina", "tramos": [{"id": "t1", "descripcion": "Mesada", "largo_m": {"valor": 24.0}, "ancho_m": {"valor": 0.6}, "quantity": 1}]}]}
    _res["5b_vigia_edificio_24m"] = [a["codigo"] for a in alertas_despiece(dual, "SILESTONE BLANCO NORTE", True)]


# ── 5c: el LLM puede cambiar el estado sin pasar por la compuerta de emisión (hallazgo por lectura, aquí probado) ──
async def test_5c_update_quote_status_sent_salta_la_compuerta(client, db_session, db_engine, mundo):
    """Presupuesto con un error comercial CRÍTICO abierto (regrueso cobrado con 1 ml por defecto): PATCH /status debe dar 422."""
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", [sector("s1", "cocina", "Cocina", [tramo("Mesada cocina", 2.6, 0.6)])])
    await guardar(db_session, [q])
    entrada = {**BASE, "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6}], "regrueso": True}  # sin regrueso_ml
    await AgentService()._execute_tool("calculate_quote", entrada, quote_id="raiz", db=db_session)
    por_api = await client.patch("/api/quotes/raiz/status", json={"status": "validated"})
    por_tool = await AgentService()._execute_tool("update_quote", {"quote_id": "raiz", "updates": {"status": "sent"}}, quote_id="raiz", db=db_session)
    estado = (await releer(db_engine, "raiz")).status
    _res["5c_update_quote_status"] = {"PATCH_status_validated_HTTP": por_api.status_code, "detalle": por_api.json().get("detail"),
                                     "tool_update_quote_resultado": por_tool, "estado_final": str(estado)}
    assert por_api.status_code == 422
    # DESPUÉS (H5 cerrado): la herramienta pasa por la misma compuerta y no cambia el estado
    assert por_tool["ok"] is False and "validado/enviado" in por_tool["error"] and "DRAFT" in str(estado).upper()
