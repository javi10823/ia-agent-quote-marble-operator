"""Al arrancar, las claves NUEVAS de catalog/config.json llegan a la base a cualquier profundidad,
sin pisar lo que editó el taller y sin revivir lo que el taller borró."""
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import catalog_dir
from app.core.config_merge import agregar_claves_nuevas


def test_agrega_clave_anidada_aunque_el_grupo_ya_exista():
    db = {"building": {"flete_mesadas_per_trip": 6}}
    nuevas = agregar_claves_nuevas(db, {"building": {"flete_mesadas_per_trip": 6, "divisor": 1.05}})
    assert db["building"]["divisor"] == 1.05
    assert nuevas == ["building.divisor"]


def test_no_pisa_un_valor_de_la_base():
    db = {"discount": {"imported_percentage": 9}}
    assert agregar_claves_nuevas(db, {"discount": {"imported_percentage": 5}}) == []
    assert db["discount"]["imported_percentage"] == 9


def test_si_la_base_tiene_un_valor_simple_y_el_archivo_un_grupo_gana_la_base():
    db = {"x": 3}
    assert agregar_claves_nuevas(db, {"x": {"a": 1}}) == []
    assert db["x"] == 3


def test_las_listas_no_se_mezclan():
    db = {"materials": {"sinteticos": ["silestone"]}}
    agregar_claves_nuevas(db, {"materials": {"sinteticos": ["silestone", "dekton"]}})
    assert db["materials"]["sinteticos"] == ["silestone"]


def test_una_localidad_borrada_no_vuelve():
    db = {"zone_aliases": {"rosario": {"sku": "ENVIOROS"}}}
    assert agregar_claves_nuevas(db, {"zone_aliases": {"rosario": {"sku": "ENVIOROS"}, "funes": {"sku": "ENVFUNES"}}}) == []
    assert "funes" not in db["zone_aliases"]


def test_una_coleccion_que_falta_entera_se_copia():
    db = {}
    assert agregar_claves_nuevas(db, {"zone_aliases": {"rosario": {"sku": "A"}}}) == ["zone_aliases"]


def test_no_comparte_objetos_con_el_archivo_y_la_segunda_corrida_no_agrega_nada():
    archivo = {"a": {"b": {"c": [1]}}}
    db: dict = {}
    agregar_claves_nuevas(db, archivo)
    db["a"]["b"]["c"].append(2)
    assert archivo["a"]["b"]["c"] == [1]
    assert agregar_claves_nuevas(db, archivo) == []


@pytest.mark.asyncio
async def test_el_arranque_agrega_claves_anidadas_en_la_tabla(db_engine, tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text(json.dumps(
        {"building": {"flete_mesadas_per_trip": 6, "divisor": 1.05}, "nueva": {"k": 1}}), encoding="utf-8")
    monkeypatch.setattr(catalog_dir, "SOURCE_CATALOG_DIR", tmp_path)
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(
            text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"),
            {"c": json.dumps({"building": {"flete_mesadas_per_trip": 8}})},
        )
        await s.commit()

    await catalog_dir._sync_config_keys(factory)

    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    cfg = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert cfg["building"] == {"flete_mesadas_per_trip": 8, "divisor": 1.05}
    assert cfg["nueva"] == {"k": 1}


@pytest.mark.asyncio
async def test_el_arranque_agrega_la_clave_vigia_a_una_config_ya_cargada(db_engine, monkeypatch):
    archivo = json.loads((catalog_dir.SOURCE_CATALOG_DIR / "config.json").read_text(encoding="utf-8"))
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"),
                        {"c": json.dumps({"iva": {"multiplier": 1.21}})})
        await s.commit()

    await catalog_dir._sync_config_keys(factory)

    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    cfg = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert cfg["vigia"] == archivo["vigia"] and cfg["vigia"]["ambientes"]["cocina"]["m2_max"] == 8.0
    assert cfg["iva"]["multiplier"] == 1.21   # lo de la base no se pisa


def test_la_lista_de_claves_que_sobreviven_se_completa_en_la_base():
    """En producción la base ya tiene la lista vieja: una clave nueva del archivo tiene que llegar igual."""
    db = {"contexto_por_ambiente": {"claves_que_sobreviven_al_calculo": ["plazo", "ambiente"]}}
    archivo = {"contexto_por_ambiente": {"claves_que_sobreviven_al_calculo": ["ambiente", "plazo", "borde_paso2_marcas"]}}
    nuevas = agregar_claves_nuevas(db, archivo)
    assert db["contexto_por_ambiente"]["claves_que_sobreviven_al_calculo"] == ["plazo", "ambiente", "borde_paso2_marcas"]
    assert nuevas == ["contexto_por_ambiente.claves_que_sobreviven_al_calculo (+1)"]


def test_completar_la_lista_no_saca_ni_duplica_nada():
    db = {"contexto_por_ambiente": {"claves_que_sobreviven_al_calculo": ["ambiente", "propia_del_taller"]}}
    archivo = {"contexto_por_ambiente": {"claves_que_sobreviven_al_calculo": ["ambiente", "plazo"]}}
    agregar_claves_nuevas(db, archivo)
    assert db["contexto_por_ambiente"]["claves_que_sobreviven_al_calculo"] == ["ambiente", "propia_del_taller", "plazo"]
    assert agregar_claves_nuevas(db, archivo) == []  # idempotente


def test_la_config_real_declara_la_lista_que_se_completa():
    """Si alguien renombra la lista en config.json, la protección dejaría de aplicar sin avisar."""
    import json
    from pathlib import Path

    from app.core.config_merge import LISTAS_QUE_SE_COMPLETAN

    cfg = json.loads((Path(__file__).resolve().parents[1] / "catalog" / "config.json").read_text(encoding="utf-8"))
    for ruta in LISTAS_QUE_SE_COMPLETAN:
        nodo = cfg
        for parte in ruta.split("."):
            nodo = nodo[parte]
        assert isinstance(nodo, list) and ("Integrada a 45" if ruta.endswith("pileta.opciones") else "borde_paso2_marcas") in nodo
