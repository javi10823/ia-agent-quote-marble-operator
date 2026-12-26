"""El prompt de la IA usa lo que se edita en Configuración (plazo y divisor de edificios), no el archivo ni el «÷1.05» fijo."""
from app.core import company_config
from app.modules.agent import agent


def _con_config(monkeypatch, cfg):
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)


def test_con_el_divisor_de_siempre_el_texto_no_cambia(monkeypatch):
    _con_config(monkeypatch, {"building": {"divisor_mano_de_obra": 1.05}})
    t = "MO ÷1.05 (excepto flete); round(precio / 1.05); 21.05 y 1.050 no se tocan"
    assert agent._con_divisor_vivo(t) == t


def test_si_cambia_el_divisor_la_ia_lo_lee_en_las_reglas(monkeypatch):
    _con_config(monkeypatch, {"building": {"divisor_mano_de_obra": 1.1}})
    out = agent._con_divisor_vivo("MO ÷1.05; round(precio_con_iva / 1.05); 21.05; 1.050")
    assert out == "MO ÷1.1; round(precio_con_iva / 1.1); 21.05; 1.050"


def test_las_reglas_de_edificio_reales_siguen_el_divisor(monkeypatch):
    _con_config(monkeypatch, {"building": {"divisor_mano_de_obra": 1.2}})
    texto = (agent.BASE_DIR / "rules" / "quote-process-buildings.md").read_text(encoding="utf-8")
    assert "1.05" in texto
    assert "1.05" not in agent._con_divisor_vivo(texto)


def test_el_plazo_del_prompt_es_el_editado_en_pantalla(monkeypatch):
    _con_config(monkeypatch, {"delivery_days": {"display": "45 dias desde la toma de medidas"}})
    out = agent._get_stable_text()
    assert "**Plazo de entrega default:** 45 dias desde la toma de medidas" in out
    _con_config(monkeypatch, {"delivery_days": {"display": "10 dias desde la toma de medidas"}})
    assert "**Plazo de entrega default:** 10 dias" in agent._get_stable_text()   # sin quedarse con el valor viejo


def test_delivery_zone_sku_se_retira_de_la_base():
    from app.core.catalog_dir import CLAVES_RETIRADAS, quitar_claves_retiradas
    cfg = {"defaults": {"delivery_zone_sku": "FLETE", "forma_pago": "Contado"}}
    assert quitar_claves_retiradas(cfg) == ["defaults.delivery_zone_sku"]
    assert cfg == {"defaults": {"forma_pago": "Contado"}}
    assert "defaults.delivery_zone_sku" in CLAVES_RETIRADAS
