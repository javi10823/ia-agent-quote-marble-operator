"""Un deploy (archivo más nuevo) no pisa la config editada en pantalla, pero sí actualiza el resto de los catálogos."""
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import catalog_dir

VIEJO = datetime(2000, 1, 1, tzinfo=timezone.utc)   # más viejo que cualquier archivo del repo


async def _contenido(factory, name):
    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name=:n"), {"n": name})).first()
    return None if row is None else (json.loads(row[0]) if isinstance(row[0], str) else row[0])


async def _sembrar(factory, name, content):
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content, updated_at) VALUES (:n, :c, :t)"),
                        {"n": name, "c": json.dumps(content), "t": VIEJO})
        await s.commit()


@pytest.mark.asyncio
async def test_el_archivo_nuevo_no_pisa_la_config_pero_si_otro_catalogo(db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    editada = {"iva": {"multiplier": 1.105, "percentage": 10.5}}
    await _sembrar(factory, "config", editada)
    await _sembrar(factory, "labor", {"viejo": True})

    await catalog_dir._sync_catalogs_from_files(factory)

    assert await _contenido(factory, "config") == editada            # intacta
    assert await _contenido(factory, "labor") != {"viejo": True}     # otro catálogo: se actualiza desde el archivo


@pytest.mark.asyncio
async def test_si_la_config_no_esta_en_la_base_se_carga_del_archivo(db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    await _sembrar(factory, "labor", {"viejo": True})   # tabla con datos, pero sin config

    await catalog_dir._sync_catalogs_from_files(factory)

    desde_archivo = json.loads((catalog_dir.SOURCE_CATALOG_DIR / "config.json").read_text(encoding="utf-8"))
    assert await _contenido(factory, "config") == desde_archivo


@pytest.mark.asyncio
async def test_las_claves_nuevas_del_archivo_entran_sin_tocar_lo_editado(db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    await _sembrar(factory, "config", {"iva": {"multiplier": 1.105, "percentage": 10.5}})

    await catalog_dir._sync_catalogs_from_files(factory)
    await catalog_dir._sync_config_keys(factory)

    cfg = await _contenido(factory, "config")
    assert cfg["iva"] == {"multiplier": 1.105, "percentage": 10.5}   # lo editado, igual
    assert "merma" in cfg or "measurements" in cfg                    # lo que faltaba entró del archivo
