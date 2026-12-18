"""El plazo (y cliente, ambiente) que el operador escribe en el chip del Paso 1 llegan a TODOS los presupuestos."""
import pytest

from tests.test_pedido_corrido_flujo import PRODUCCION, _familia  # noqa: F401  (fixture autouse del splitter)
from tests.test_pedido_corrido_flujo import _sin_ia_en_el_splitter  # noqa: F401
from tests.test_project_inferred_text_only import _new_quote, _patch_pipeline, _run


@pytest.mark.asyncio
async def test_el_plazo_del_chip_llega_a_los_dos_presupuestos_y_a_datos(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, PRODUCCION)
    fam = await _familia(db_session, qid)
    assert len(fam) == 2
    for q in fam:
        assert q.quote_breakdown.get("plazo") == "3 semanas", q.id
        assert q.quote_breakdown.get("delivery_days") == "3 semanas", q.id
        assert (await client.get(f"/api/quotes/{q.id}/pedido")).json()["datos"]["plazo"] == "3 semanas"
        assert q.client_name == "javier olivieri"
        assert q.quote_breakdown["ambiente"]["clave"] in ("cocina", "bano")


@pytest.mark.asyncio
async def test_el_plazo_del_chip_llega_con_un_solo_ambiente(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "Cliente: Ana · Ambiente: Baño · Plazo: 3 semanas\r\n\r\nvanitory de 1 x 0,55 en silestone blanco norte")
    (q,) = await _familia(db_session, qid)
    assert q.quote_breakdown.get("plazo") == "3 semanas"
    assert (await client.get(f"/api/quotes/{qid}/pedido")).json()["datos"]["plazo"] == "3 semanas"


@pytest.mark.asyncio
async def test_el_plazo_escrito_como_renglon_del_brief_tambien_manda(db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "Plazo: 45 días\nvanitory de 1 x 0,55 en silestone blanco norte")
    (q,) = await _familia(db_session, qid)
    assert q.quote_breakdown.get("plazo") == "45 días"


@pytest.mark.asyncio
async def test_sin_plazo_escrito_no_se_inventa_uno(db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "Cliente: Ana · Ambiente: Baño · Plazo:\r\n\r\nvanitory de 1 x 0,55 en silestone blanco norte")
    (q,) = await _familia(db_session, qid)
    assert "plazo" not in q.quote_breakdown


@pytest.mark.asyncio
async def test_cliente_y_localidad_del_brief_no_se_pierden_con_el_plazo(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {"localidad": "Rosario"})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, PRODUCCION)
    for q in await _familia(db_session, qid):
        assert q.client_name == "javier olivieri" and q.quote_breakdown["plazo"] == "3 semanas"
        assert q.quote_breakdown["ambiente"]["etiqueta"]
