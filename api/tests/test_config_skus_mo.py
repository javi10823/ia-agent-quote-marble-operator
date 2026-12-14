"""Códigos de mano de obra (labor.json): se eligen en Configuración y el cálculo los usa."""
import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import company_config
from app.modules.config_ui.campos import CAMPOS, POR_RUTA

_ARCHIVO = json.loads((Path(company_config.__file__).resolve().parents[2] / "catalog" / "config.json").read_text(encoding="utf-8"))
_LABOR = {x["sku"] for x in json.loads((Path(company_config.__file__).resolve().parents[2] / "catalog" / "labor.json").read_text(encoding="utf-8"))}


def _viva(monkeypatch, cfg):
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)


def test_los_codigos_de_siempre_son_los_mismos_que_estaban_en_el_codigo(monkeypatch):
    _viva(monkeypatch, {})
    esperado = {("pegadopileta", False): "PEGADOPILETA", ("pegadopileta", True): "PILETADEKTON/NEOLITH",
                ("pileta_apoyo", False): "AGUJEROAPOYO", ("pileta_apoyo", True): "PILETAAPOYODEKTON/NEO",
                ("anafe", False): "ANAFE", ("anafe", True): "ANAFEDEKTON/NEOLITH",
                ("colocacion", False): "COLOCACION", ("colocacion", True): "COLOCACIONDEKTON/NEOLITH",
                ("faldon", False): "FALDON", ("faldon", True): "FALDONDEKTON/NEOLITH",
                ("corte45", False): "CORTE45", ("corte45", True): "CORTE45DEKTON/NEOLITH",
                ("tomas", False): "TOMAS", ("tomas", True): "TOMASDEKTON/NEO",
                ("pulido", False): "PUL", ("pulido", True): "PUL2",
                ("regrueso", False): "REGRUESO", ("regrueso", True): "REGRUESO", ("buna", False): "MOLBUÑA"}
    for (servicio, sint), sku in esperado.items():
        assert company_config.sku_mano_de_obra(servicio, sint) == sku
        assert sku in _LABOR                                         # y existen en labor.json


def test_todos_los_campos_de_codigos_traen_su_valor_de_siempre_y_existen_en_labor():
    campos = [c for c in CAMPOS if c.catalogo == "labor"]
    assert len(campos) == 18
    assert all(c.defecto in _LABOR for c in campos)


def test_la_config_manda_y_lo_roto_cae_en_lo_de_siempre(monkeypatch):
    _viva(monkeypatch, {"labor_skus": {"anafe": {"normal": " ANAFE2 ", "sinterizado": ""}, "tomas": "texto", "pulido": {}}})
    assert company_config.sku_mano_de_obra("anafe") == "ANAFE2"
    assert company_config.sku_mano_de_obra("anafe", True) == "ANAFE2"          # sin sinterizado: usa el común
    assert company_config.sku_mano_de_obra("tomas", True) == "TOMASDEKTON/NEO"  # valor roto: el de siempre
    assert company_config.sku_mano_de_obra("pulido") == "PUL"
    with pytest.raises(KeyError):
        company_config.sku_mano_de_obra("inventado")


def test_el_calculo_usa_el_codigo_de_la_config(monkeypatch):
    """Cambiar el código de colocación en Configuración cambia qué precio busca el calculador."""
    from app.modules.quote_engine import calculator

    pedidos: list[str] = []
    monkeypatch.setattr(calculator, "catalog_lookup", lambda cat, sku: pedidos.append(sku) or {"found": True, "price_ars": 10, "price_ars_base": 8})
    _viva(monkeypatch, {"labor_skus": {"colocacion": {"normal": "COLOCACIONNUEVA", "sinterizado": "COLOCACIONSINT"}}})
    assert calculator._get_mo_price(calculator._sku_mo("colocacion", False)) == (10, 8)
    calculator._get_mo_price(calculator._sku_mo("colocacion", True))
    assert pedidos == ["COLOCACIONNUEVA", "COLOCACIONSINT"]


@pytest.mark.asyncio
async def test_el_patch_rechaza_un_codigo_que_no_existe_en_labor_y_guarda_uno_que_si(client, db_engine, monkeypatch):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"), {"c": json.dumps({"labor_skus": _ARCHIVO["labor_skus"]})})
        await s.commit()
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    malo = await client.patch("/api/config/campos", json={"cambios": {"labor_skus.anafe.normal": "NOEXISTE"}})
    assert malo.status_code == 422 and "labor_skus.anafe.normal" in malo.json()["detail"]["errores"]
    ok = await client.patch("/api/config/campos", json={"cambios": {"labor_skus.anafe.normal": "AGUJEROAPOYO"}})
    assert ok.status_code == 200, ok.text
    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    guardada = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert guardada["labor_skus"]["anafe"] == {"normal": "AGUJEROAPOYO", "sinterizado": "ANAFEDEKTON/NEOLITH"}
