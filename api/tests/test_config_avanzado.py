"""Sección «Avanzado»: la IA y las reglas nuevas del taller se manejan desde Configuración, con lo de siempre por defecto."""
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.agent.tools import catalog_tool
from app.modules.config_ui.campos import CAMPOS, POR_RUTA, validar
from app.modules.quote_engine import taller_rules


def test_los_defectos_son_los_que_usa_el_codigo_sin_config():
    """Sin la clave, el sistema usa estos valores (catalog_tool / taller_rules / agent): la pantalla muestra lo mismo."""
    usa_el_codigo = {"use_opus_for_plans": True, "use_opus_after_despiece": True, "rotate_plan_images": False, "max_examples": 1,
                     "dual_read_enabled": True, "plan_rasterization_dpi": 300, "multi_crop_enabled": True, "max_paginas_plano": 6,   # config.json la trae en True
                     "taller_rules_mode": "off", "operator_negation_mode": "off"}
    campos = {c.ruta.split(".", 1)[1]: c for c in CAMPOS if c.seccion == "avanzado"}
    assert {k: c.defecto for k, c in campos.items()} == usa_el_codigo


def test_los_modos_solo_aceptan_los_tres_valores():
    for ruta in ("ai_engine.taller_rules_mode", "ai_engine.operator_negation_mode"):
        assert validar(POR_RUTA[ruta], " Shadow".lower()) == "shadow"
        for malo in ("enforced", "", "ON", 1):
            with pytest.raises(ValueError):
                validar(POR_RUTA[ruta], malo)


def test_los_numeros_de_la_ia_son_enteros_con_limites():
    for ruta, malo in (("ai_engine.plan_rasterization_dpi", 50), ("ai_engine.plan_rasterization_dpi", 600), ("ai_engine.plan_rasterization_dpi", 300.5),
                       ("ai_engine.max_examples", -1), ("ai_engine.max_examples", 6)):
        with pytest.raises(ValueError):
            validar(POR_RUTA[ruta], malo)


@pytest.mark.asyncio
async def test_prender_un_modo_en_pantalla_lo_ve_el_codigo_sin_reiniciar(client, db_engine, monkeypatch):
    cfg = {"ai_engine": {"use_opus_for_plans": True, "taller_rules_mode": "off", "otra_clave": 7}}
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"), {"c": json.dumps(cfg)})
        await s.commit()
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    monkeypatch.setattr(catalog_tool, "get_ai_config", lambda: json.loads(json.dumps(cfg["ai_engine"])))   # lo que lee la base hoy
    assert taller_rules.modo() == "off"

    r = await client.patch("/api/config/campos", json={"cambios": {"ai_engine.taller_rules_mode": "shadow", "ai_engine.max_examples": 2}})
    assert r.status_code == 200, r.text
    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    guardada = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert guardada["ai_engine"] == {"use_opus_for_plans": True, "taller_rules_mode": "shadow", "otra_clave": 7, "max_examples": 2}
    monkeypatch.setattr(catalog_tool, "get_ai_config", lambda: guardada["ai_engine"])
    assert taller_rules.modo() == "shadow"

    malo = await client.patch("/api/config/campos", json={"cambios": {"ai_engine.taller_rules_mode": "enforced"}})
    assert malo.status_code == 422 and "ai_engine.taller_rules_mode" in malo.json()["detail"]["errores"]
