"""Interruptor `emision.bloqueo_por_errores_activo`: encendido por defecto frena la emisión con errores graves;
apagado, la deja pasar y solo registra. Un error en la config nunca apaga el bloqueo (si falta la clave, bloquea)."""
import copy
import logging

import pytest

from app.core import company_config
from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision
from tests.test_emision_bloqueada import (  # noqa: F401  (fixtures y ayudas del PR 2)
    VIAS, _borrador, _calcular, _emitir, _flete, emisiones,
)


def _config_con(monkeypatch, emision):
    base = copy.deepcopy(company_config.get_config())
    if emision is None:
        base.pop("emision", None)
    else:
        base["emision"] = emision
    monkeypatch.setattr(company_config, "get_config", lambda: base)


async def _regrueso_sin_metros(db_session):
    await _borrador(db_session)
    assert (await _calcular(db_session, regrueso=True))["ok"] is True  # 1 ml por defecto: error comercial crítico


def test_la_config_real_trae_el_interruptor_encendido():
    assert company_config.get("emision.bloqueo_por_errores_activo") is True


async def test_apagado_deja_emitir_y_lo_registra(client, db_session, emisiones, monkeypatch, caplog):
    await _regrueso_sin_metros(db_session)
    _config_con(monkeypatch, {"bloqueo_por_errores_activo": False})
    with caplog.at_level(logging.WARNING):
        for via in ("generate", "validate", "regenerate"):
            r = await _emitir(client, via)
            assert r.status_code == 200, (via, r.text)
    assert emisiones.llamadas.count("generate_documents") == 3
    assert "[emision-sombra]" in caplog.text and "1 ml" in caplog.text


async def test_apagado_tambien_deja_pasar_el_cambio_de_estado(client, db_session, emisiones, monkeypatch):
    await _regrueso_sin_metros(db_session)
    _config_con(monkeypatch, {"bloqueo_por_errores_activo": False})
    r = await _emitir(client, "status")
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("emision", [None, {}, {"bloqueo_por_errores_activo": True}])
@pytest.mark.parametrize("via", VIAS)
async def test_encendido_o_sin_la_clave_sigue_bloqueando(client, db_session, emisiones, monkeypatch, via, emision):
    await _regrueso_sin_metros(db_session)
    _config_con(monkeypatch, emision)
    r = await _emitir(client, via)
    assert r.status_code == 422, (via, r.text)
    assert "1 ml" in str(r.json()["detail"])
    assert emisiones.llamadas == []


def test_sin_desglose_no_hay_errores():
    assert errores_que_bloquean_emision(None) == [] and errores_que_bloquean_emision({}) == []
