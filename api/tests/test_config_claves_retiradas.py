"""Las claves muertas de config.json se retiran del archivo y de la base (con backup)."""
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import catalog_dir
from app.core.catalog_dir import CLAVES_RETIRADAS, quitar_claves_retiradas


def _tiene(cfg: dict, ruta: str) -> bool:
    nodo = cfg
    for k in ruta.split("."):
        if not isinstance(nodo, dict) or k not in nodo:
            return False
        nodo = nodo[k]
    return True


def test_el_archivo_ya_no_trae_ninguna_clave_retirada():
    cfg = json.loads((catalog_dir.SOURCE_CATALOG_DIR / "config.json").read_text(encoding="utf-8"))
    assert [r for r in CLAVES_RETIRADAS if _tiene(cfg, r)] == []


def test_quita_solo_las_retiradas_y_no_toca_lo_demas():
    cfg = {
        "building": {"colocacion": False, "flete_mesadas_per_trip": 8, "discount_percentage": 18},
        "stock": {"default": False},
        "discount": {"applies_to": "material_only", "imported_percentage": 9},
        "pricing": {"usd_rounding": "floor"},
    }
    quitadas = quitar_claves_retiradas(cfg)
    assert set(quitadas) == {"building.colocacion", "building.discount_percentage", "stock", "discount.applies_to", "pricing"}
    assert cfg == {"building": {"flete_mesadas_per_trip": 8}, "discount": {"imported_percentage": 9}}
    assert quitar_claves_retiradas(cfg) == []  # segunda vez: nada


def test_ninguna_clave_retirada_la_lee_el_codigo():
    import re
    from pathlib import Path

    app = Path(catalog_dir.BASE_DIR) / "app"
    codigo = "\n".join(p.read_text(encoding="utf-8") for p in app.rglob("*.py") if "business_rules" not in p.parts and p.name != "catalog_dir.py")
    for ruta in CLAVES_RETIRADAS:
        # ruta completa entre comillas («building.colocacion») o lectura de la config con ese grupo
        # como primer segmento («cfg("stock.default")», «get("pricing")»).
        raiz = ruta.split(".")[0]
        patrones = [r"""["']""" + re.escape(ruta) + r"""["']""", r"""\b(?:get|cfg|_cfg)\(\s*["']""" + re.escape(raiz) + r"""["'.]"""]
        patrones = patrones[:1] if "." in ruta else patrones[1:]
        for pat in patrones:
            assert not re.search(pat, codigo), ruta


@pytest.mark.asyncio
async def test_el_arranque_las_saca_de_la_base_y_deja_backup(db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    viejo = {"stock": {"default": False}, "building": {"colocacion": False, "flete_mesadas_per_trip": 8}}
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"), {"c": json.dumps(viejo)})
        await s.commit()

    await catalog_dir._retire_config_keys(factory)

    async with factory() as s:
        cfg = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()[0]
        bk = (await s.execute(text("SELECT content FROM catalog_backups WHERE catalog_name='config'"))).all()
    cfg = json.loads(cfg) if isinstance(cfg, str) else cfg
    assert cfg == {"building": {"flete_mesadas_per_trip": 8}}
    assert len(bk) == 1 and json.loads(bk[0][0]) == viejo

    await catalog_dir._retire_config_keys(factory)  # segunda corrida: sin otro backup
    async with factory() as s:
        assert len((await s.execute(text("SELECT 1 FROM catalog_backups WHERE catalog_name='config'"))).all()) == 1
