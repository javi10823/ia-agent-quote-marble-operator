"""Repaso final de Configuración: lo que queda fuera de la pantalla está a la vista y no crece sin que alguien lo decida."""
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.business_rules.overview import ARCHIVO, build_overview


def test_las_unicas_reglas_que_no_se_editan_en_pantalla_son_las_de_localidades():
    """Ninguna regla con números/textos en config.json queda fuera de la pantalla, salvo la tabla de localidades
    (`zone_aliases`: 36 localidades con su código de flete y si llevan pulido extra), que se cambia pidiéndolo.
    Si aparece otra regla «archivo», hay que sumarle su campo en `config_ui/campos.py` (o decidir a propósito dejarla)."""
    fuera = [(sec["id"], r["claves"]) for sec in build_overview()["sections"] for r in sec["rules"] if r["kind"] == ARCHIVO]
    assert fuera, "si ya no queda ninguna, este test se puede borrar"
    assert all("zone_aliases" in claves for _, claves in fuera), fuera


@pytest.mark.asyncio
async def test_la_localidad_por_defecto_tiene_que_ser_una_cargada(client, db_engine, monkeypatch):
    cfg = {"defaults": {"localidad_por_defecto": "rosario"}, "zone_aliases": {"rosario": {"sku": "ENVIOROS"}, "Funes": {"sku": "ENVIOFUN"}}}
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"), {"c": json.dumps(cfg)})
        await s.commit()
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    malo = await client.patch("/api/config/campos", json={"cambios": {"defaults.localidad_por_defecto": "Narnia"}})
    assert malo.status_code == 422 and "defaults.localidad_por_defecto" in malo.json()["detail"]["errores"]
    ok = await client.patch("/api/config/campos", json={"cambios": {"defaults.localidad_por_defecto": " funes "}})
    assert ok.status_code == 200, ok.text
    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    assert (json.loads(row[0]) if isinstance(row[0], str) else row[0])["defaults"]["localidad_por_defecto"] == "funes"
