"""Lo que se edita en Configuración lo ven todos los consumidores sin reiniciar."""
import time

import pytest

from app.core import company_config


def _cfg(**cambios):
    cfg = dict(company_config.get_config())
    cfg.update(cambios)
    return cfg


def test_el_cache_puesto_a_mano_no_vence(monkeypatch):
    monkeypatch.setattr(company_config, "_cache", {"iva": {"multiplier": 1.5}})
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert company_config.get("iva.multiplier") == 1.5


def test_el_cache_vence_y_se_vuelve_a_leer(monkeypatch):
    monkeypatch.setattr(company_config, "_cache", {"iva": {"multiplier": 9.9}})
    monkeypatch.setattr(company_config, "_cache_ts", time.monotonic() - company_config.CACHE_TTL_SEGUNDOS - 1)
    # vencido: recarga de la base/archivo y no devuelve el valor viejo
    assert company_config.get("iva.multiplier") != 9.9


def test_invalidar_limpia_el_cache():
    company_config.invalidate_config_cache()
    assert company_config._cache is None and company_config._cache_ts is None


def test_el_iva_del_catalogo_sigue_a_la_config(monkeypatch):
    from app.modules.agent.tools.catalog_tool import _get_iva_multiplier

    monkeypatch.setattr(company_config, "_cache", _cfg(iva={"multiplier": 1.105, "percentage": 10.5}))
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert _get_iva_multiplier() == 1.105


def test_el_validador_usa_el_iva_y_el_umbral_de_merma_vigentes(monkeypatch):
    from app.modules.agent.tools import validation_tool as v

    monkeypatch.setattr(company_config, "_cache", _cfg(iva={"multiplier": 1.105, "percentage": 10.5},
                                                      merma={"small_piece_threshold_m2": 2.5}))
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert v._iva() == 1.105
    assert v._umbral_merma() == 2.5


def test_el_pdf_lee_empresa_y_condiciones_de_la_config_viva(monkeypatch):
    from app.modules.agent.tools.document_tool import _load_company_config

    monkeypatch.setattr(company_config, "_cache", _cfg(
        company={"name": "OTRA"}, conditions={"general": "COND X", "payment": "PAGO Y"}))
    monkeypatch.setattr(company_config, "_cache_ts", None)
    co = _load_company_config()
    assert co["name"] == "OTRA" and co["conditions_general"] == "COND X" and co["conditions_payment"] == "PAGO Y"


def test_ai_config_vence_y_se_invalida(monkeypatch):
    from app.modules.agent.tools import catalog_tool as ct

    monkeypatch.setattr(ct, "_ai_config_cache", {"max_examples": 99})
    monkeypatch.setattr(ct, "_ai_config_ts", time.monotonic() - company_config.CACHE_TTL_SEGUNDOS - 1)
    assert ct.get_ai_config().get("max_examples") != 99
    ct.invalidate_ai_config_cache()
    assert ct._ai_config_cache is None and ct._ai_config_ts is None


@pytest.mark.asyncio
async def test_guardar_config_invalida_tambien_el_cache_de_ia(client, monkeypatch):
    from app.modules.agent.tools import catalog_tool as ct

    llamadas = []
    monkeypatch.setattr(ct, "invalidate_ai_config_cache", lambda: llamadas.append(1))
    r = await client.put("/api/catalog/config", json={"content": dict(company_config.get_config())})
    assert r.status_code == 200
    assert llamadas
