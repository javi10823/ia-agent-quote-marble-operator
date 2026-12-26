"""El interruptor `emision.bloqueo_por_errores_activo` también manda en el camino del chat (herramienta generate_documents)."""
import copy

from app.core import company_config
from app.modules.agent.agent import AgentService
from tests.test_emision_bloqueada import _borrador, _calcular, _flete, emisiones  # noqa: F401
from tests.pedido_fixtures import releer


def _con_error_grave(monkeypatch):
    """Un error grave de validación en el camino del chat (el mismo resultado en las dos referencias a la función)."""
    from app.modules.agent import agent as ag
    from app.modules.agent.tools import validation_tool as vt

    falso = lambda q: vt.ValidationResult(ok=False, errors=["dato inválido de prueba"])  # noqa: E731
    monkeypatch.setattr(ag, "validate_despiece", falso)
    monkeypatch.setattr(vt, "validate_despiece", falso)


async def _quote_data(db_engine):
    return dict((await releer(db_engine, "raiz")).quote_breakdown)


async def _generar(db_session, qdata):
    return await AgentService()._execute_tool("generate_documents", {"quotes": [qdata]}, quote_id="raiz", db=db_session)


async def test_chat_con_dato_invalido_bloquea_y_apagado_no_frena(db_session, db_engine, emisiones, monkeypatch):
    await _borrador(db_session)
    assert (await _calcular(db_session))["ok"] is True
    qdata = await _quote_data(db_engine)
    _con_error_grave(monkeypatch)
    r = await _generar(db_session, qdata)
    assert r.get("ok") is False and "dato inválido de prueba" in r.get("error", ""), r
    assert emisiones.llamadas == []

    base = copy.deepcopy(company_config.get_config())
    base["emision"] = {"bloqueo_por_errores_activo": False}
    monkeypatch.setattr(company_config, "get_config", lambda: base)
    r2 = await _generar(db_session, qdata)
    assert "dato inválido de prueba" not in str(r2.get("error", "")), r2
