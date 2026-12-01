"""La pantalla «Reglas de negocio» lee los valores EN VIVO de la configuración."""
import pytest

from app.core import company_config
from app.modules.business_rules.overview import build_overview


def _texto(ov):
    return " ".join(r["text"] for s in ov["sections"] for r in s["rules"])


def test_cada_seccion_tiene_reglas_y_cada_regla_dice_de_donde_sale():
    ov = build_overview()
    assert len(ov["sections"]) >= 7
    for s in ov["sections"]:
        assert s["title"] and s["rules"], s["id"]
        for r in s["rules"]:
            assert r["kind"] in ("valor", "codigo") and r["text"].strip()


def test_los_valores_salen_de_la_configuracion(monkeypatch):
    cfg = dict(company_config.get_config())
    cfg["discount"] = {**cfg["discount"], "imported_percentage": 7, "building_percentage": 22}
    cfg["iva"] = {"multiplier": 1.105, "percentage": 10.5}
    monkeypatch.setattr(company_config, "_cache", cfg)
    t = _texto(build_overview())
    assert "7 %" in t and "22 %" in t and "10,5 %" in t and "1,105" in t


def test_con_la_configuracion_actual_dice_lo_que_calcula_el_sistema():
    t = _texto(build_overview())
    assert "21 %" in t            # IVA
    assert "5 %" in t and "8 %" in t and "18 %" in t     # descuentos importado / nacional / edificio
    assert "una sola vez" in t    # flete por obra


@pytest.mark.asyncio
async def test_el_endpoint_responde_con_sesion(client):
    r = await client.get("/api/reglas-de-negocio")
    assert r.status_code == 200
    assert r.json()["sections"]
