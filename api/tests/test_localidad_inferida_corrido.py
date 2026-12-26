"""La localidad que el análisis del brief encuentra («Colocacion en Rosario») se guarda como dato del pedido.

Caso de producción (18/12): la obra salía «QA corrido 2 - Rosario» pero `datos.localidad`, `quote.localidad` y
`bd.localidad` quedaban vacíos. La que escribe el operador manda siempre; si el análisis no encuentra ciudad, no se
inventa."""
import pytest

from tests.test_pedido_corrido_flujo import _familia  # noqa: F401
from tests.test_pedido_corrido_flujo import _sin_ia_en_el_splitter  # noqa: F401  (fixture autouse del splitter)
from tests.test_project_inferred_text_only import _new_quote, _patch_pipeline, _run

CHIP = "Cliente: QA corrido 2 · Ambiente: cocina · Plazo: 3 semanas\r\n\r\n"
BRIEF = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal y isla en mismo material de 1 x 1 metros. "
                "y vanitory de 1 metro x 0,60 en marmol blanco. Colocacion en Rosario")


def _modelo(monkeypatch, localidad):
    """El análisis del brief: devuelve la localidad (o no) en `data_known`, como el modelo real."""
    async def _ctx(*_a, **_k):
        known = [{"field": "Localidad", "value": localidad, "source": "brief"}] if localidad else []
        return {"data_known": known, "assumptions": [], "pending_questions": [], "_brief_analysis_raw": {}}

    monkeypatch.setattr("app.modules.quote_engine.context_analyzer.build_context_analysis", _ctx)


@pytest.mark.asyncio
async def test_la_localidad_del_analisis_se_guarda_en_todos_y_la_obra_sigue_igual(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    _modelo(monkeypatch, "Rosario")
    qid = await _new_quote(db_session)
    await _run(db_session, qid, BRIEF)
    fam = await _familia(db_session, qid)
    assert len(fam) == 2
    for q in fam:
        assert q.localidad == "Rosario", q.id
        assert q.quote_breakdown.get("localidad") == "Rosario", q.id
        datos = (await client.get(f"/api/quotes/{q.id}/pedido")).json()["datos"]
        assert datos["localidad"] == "Rosario"
        assert datos["obra"] == {"valor": "QA corrido 2 - Rosario", "origen": "cliente_localidad"}
        assert q.project == "QA corrido 2 - Rosario"


@pytest.mark.asyncio
async def test_sin_ciudad_en_el_pedido_va_la_de_configuracion_marcada(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    _modelo(monkeypatch, None)
    qid = await _new_quote(db_session)
    await _run(db_session, qid, CHIP + BRIEF.split("\r\n\r\n", 1)[1].replace(". Colocacion en Rosario", ""))
    fam = await _familia(db_session, qid)
    assert len(fam) == 2
    for q in fam:
        assert q.localidad == "Rosario" and q.quote_breakdown.get("localidad") == "Rosario"
        assert q.project.endswith("- Rosario")
        assert (await client.get(f"/api/quotes/{q.id}/pedido")).json()["datos"]["localidad"] == "Rosario"


@pytest.mark.asyncio
async def test_la_localidad_del_operador_manda_sobre_la_inferida(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    _modelo(monkeypatch, "Rosario")
    qid = await _new_quote(db_session, localidad="Funes")
    await _run(db_session, qid, BRIEF)
    for q in await _familia(db_session, qid):
        assert q.localidad == "Funes" and q.quote_breakdown.get("localidad") == "Funes", q.id
        assert (await client.get(f"/api/quotes/{q.id}/pedido")).json()["datos"]["localidad"] == "Funes"
