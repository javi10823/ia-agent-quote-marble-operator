"""El parser de planos de edificio usa el modelo de la config (el ID fijo anterior fue retirado)."""
from app.modules.quote_engine import visual_edificio_parser as vp


def test_usa_el_modelo_de_la_config_y_no_uno_fijo(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ANTHROPIC_MODEL", "claude-sonnet-4-6")
    req = vp._build_extraction_request(b"x")
    assert req["model"] == "claude-sonnet-4-6"
    assert req["temperature"] == 0 and req["max_tokens"] == vp.MAX_TOKENS_PER_PAGE
    assert "20250514" not in vp.__file__ and not hasattr(vp, "EXTRACTION_MODEL")


def test_con_un_modelo_5x_no_manda_temperature_y_da_margen(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ANTHROPIC_MODEL", "claude-sonnet-5-5")
    req = vp._build_extraction_request(b"x")
    assert req["model"] == "claude-sonnet-5-5"
    assert "temperature" not in req and req["max_tokens"] > vp.MAX_TOKENS_PER_PAGE
