"""Esquema declarativo de campos de Configuración: lectura, validación y guardado por ruta."""
import json

import copy

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import company_config
from app.modules.config_ui.campos import CAMPOS, POR_RUTA, SECCIONES, rutas_en_pantalla, validar


def test_cada_campo_tiene_por_defecto_el_valor_que_ya_usa_el_sistema():
    for c in CAMPOS:
        actual = company_config.get(c.ruta)
        assert actual is not None, f"{c.ruta} no está en config.json"
        assert actual == c.defecto, f"{c.id}: defecto {c.defecto!r} != config {actual!r}"


def test_ids_y_rutas_son_unicos_y_los_numericos_tienen_limites():
    assert len({c.id for c in CAMPOS}) == len(CAMPOS) == len({c.ruta for c in CAMPOS})
    for c in CAMPOS:
        if c.tipo in ("metros", "numero", "porcentaje"):
            assert c.minimo is not None and c.maximo is not None and c.minimo <= c.defecto <= c.maximo, c.id


def test_hay_126_campos_todos_a_la_vista():
    assert len(CAMPOS) == 126
    assert len(rutas_en_pantalla()) == 126 + 5          # + iva.multiplier, delivery_days.display y el texto de cada tramo (derivados)
    assert "defaults.delivery_zone_sku" not in POR_RUTA   # clave muerta: ya no se ofrece


@pytest.mark.parametrize("campo,valor", [
    ("discount.imported_percentage", 51), ("discount.imported_percentage", -1),
    ("discount.imported_percentage", "7"), ("discount.imported_percentage", True),
    ("discount.imported_percentage", float("nan")), ("measurements.default_depth", 0),
    ("defaults.sin_pileta_cobra_agujero", "si"), ("defaults.forma_pago", "  "),
])
def test_valores_invalidos_se_rechazan(campo, valor):
    with pytest.raises(ValueError):
        validar(POR_RUTA[campo], valor)


def test_valores_validos_pasan():
    assert validar(POR_RUTA["discount.imported_percentage"], 7.5) == 7.5
    assert validar(POR_RUTA["defaults.forma_pago"], " Contado ") == "Contado"
    assert validar(POR_RUTA["defaults.sin_pileta_cobra_agujero"], False) is False


@pytest.mark.asyncio
async def test_get_devuelve_los_126_campos_con_su_valor(client):
    r = await client.get("/api/config/campos")
    assert r.status_code == 200
    data = r.json()
    assert [s["id"] for s in data["secciones"]] == ["mesada", "operativos", "descuentos", "costing", "edificios", "materiales", "paso2", "mano_de_obra", "avanzado", "pdf", "vigia", "datos_ia", "modelo_propio"]
    assert len(data["campos"]) == 126
    d = {c["id"]: c for c in data["campos"]}
    assert d["discount_imported_percentage"]["valor"] == 5 and d["default_depth"]["valor"] == 0.6
    assert d["forma_pago"]["oculto"] is False and d["colocacion_particulares"]["valor"] is True


async def _sembrar(db_engine, cfg):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"), {"c": json.dumps(cfg)})
        await s.commit()
    return factory


async def _leer(factory):
    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    return json.loads(row[0]) if isinstance(row[0], str) else row[0]


@pytest.mark.asyncio
async def test_patch_guarda_solo_lo_que_se_manda_y_no_toca_el_resto(client, db_engine, monkeypatch):
    from app.modules.catalog import router as cat
    from app.core.database import AsyncSessionLocal  # noqa: F401  (el router lo usa para guardar)

    base = {"discount": {"imported_percentage": 5, "national_percentage": 8}, "ai_engine": {"taller_rules_mode": "shadow"},
            "contexto": {"bloqueo_activo": True}}
    factory = await _sembrar(db_engine, base)
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)

    r = await client.patch("/api/config/campos", json={"cambios": {"discount.imported_percentage": 7, "merma.small_piece_threshold_m2": 2}})
    assert r.status_code == 200, r.text
    cfg = await _leer(factory)
    assert cfg["discount"] == {"imported_percentage": 7, "national_percentage": 8}   # lo demás intacto
    assert cfg["merma"] == {"small_piece_threshold_m2": 2}                            # ruta nueva creada
    assert cfg["ai_engine"] == {"taller_rules_mode": "shadow"} and cfg["contexto"] == {"bloqueo_activo": True}
    async with factory() as s:
        assert len((await s.execute(text("SELECT 1 FROM catalog_backups WHERE catalog_name='config'"))).all()) == 1


@pytest.mark.asyncio
async def test_patch_rechaza_con_422_por_campo_y_no_guarda_nada(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"discount": {"imported_percentage": 5}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {
        "discount.imported_percentage": 99, "iva.multiplier": 2, "defaults.forma_pago": "Contado"}})
    assert r.status_code == 422
    errores = r.json()["detail"]["errores"]
    assert set(errores) == {"discount.imported_percentage", "iva.multiplier"}   # el válido no frena el reporte, pero nada se guarda
    assert (await _leer(factory))["discount"]["imported_percentage"] == 5


@pytest.mark.asyncio
async def test_patch_vacio_es_422(client):
    r = await client.patch("/api/config/campos", json={"cambios": {}})
    assert r.status_code == 422


def test_listas_se_limpian_y_se_validan():
    c = POR_RUTA["materials.sinteticos"]
    assert validar(c, [" Silestone ", "DEKTON", "dekton", ""]) == ["silestone", "dekton"]
    for malo in ([], [""], "silestone", [1], [f"m{i}" for i in range(31)], ["a" * 41]):
        with pytest.raises(ValueError):
            validar(c, malo)


@pytest.mark.asyncio
async def test_patch_de_lista_y_placa_cambia_lo_que_ve_el_calculador(client, db_engine, monkeypatch):
    from app.modules.quote_engine import calculator as calc

    factory = await _sembrar(db_engine, {"materials": {"sinteticos": ["silestone"]}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {"materials.sinteticos": ["Silestone", "Granito"], "plate_sizes.estandar.m2": 4.5}})
    assert r.status_code == 200, r.text
    cfg = await _leer(factory)
    assert cfg["materials"]["sinteticos"] == ["silestone", "granito"] and cfg["plate_sizes"]["estandar"]["m2"] == 4.5
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)
    assert "granito" in calc.sinteticos()


@pytest.mark.asyncio
async def test_iva_y_plazo_actualizan_sus_derivados(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"iva": {"multiplier": 1.21, "percentage": 21},
                                         "delivery_days": {"default": 30, "display": "30 dias desde la toma de medidas"}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {"iva.percentage": 10.5, "delivery_days.default": 45}})
    assert r.status_code == 200, r.text
    cfg = await _leer(factory)
    assert cfg["iva"] == {"multiplier": 1.105, "percentage": 10.5}
    assert cfg["delivery_days"]["default"] == 45
    assert cfg["delivery_days"]["display"] == "45 dias desde la toma de medidas"


_TRAMOS = [{"max_m2": 3, "days": 20, "display": "20 dias desde la toma de medidas"},
           {"max_m2": 6, "days": 30, "display": "30 dias desde la toma de medidas"},
           {"max_m2": 999, "days": 40, "display": "40 dias desde la toma de medidas"}]


@pytest.mark.asyncio
async def test_tramos_de_plazo_se_editan_y_actualizan_su_texto(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"delivery_days": {"default": 30, "range_enabled": True, "tiers": copy.deepcopy(_TRAMOS)}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {
        "delivery_days.tiers.0.max_m2": 2.5, "delivery_days.tiers.0.days": 15, "delivery_days.tiers.2.days": 55}})
    assert r.status_code == 200, r.text
    t = (await _leer(factory))["delivery_days"]["tiers"]
    assert t[0] == {"max_m2": 2.5, "days": 15, "display": "15 dias desde la toma de medidas"}
    assert t[1] == _TRAMOS[1]                                   # lo que no se tocó queda igual
    assert t[2] == {"max_m2": 999, "days": 55, "display": "55 dias desde la toma de medidas"}


@pytest.mark.asyncio
async def test_tramos_desordenados_son_422_y_no_guardan(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"delivery_days": {"tiers": copy.deepcopy(_TRAMOS)}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {"delivery_days.tiers.0.max_m2": 8}})
    assert r.status_code == 422
    assert (await _leer(factory))["delivery_days"]["tiers"] == _TRAMOS


def test_company_config_lee_un_lugar_de_una_lista(monkeypatch):
    from app.core import company_config
    monkeypatch.setattr(company_config, "get_config", lambda: {"delivery_days": {"tiers": copy.deepcopy(_TRAMOS)}})
    assert company_config.get("delivery_days.tiers.1.days") == 30
    assert company_config.get("delivery_days.tiers.7.days", "x") == "x"


def test_iva_y_plazo_tienen_limites():
    for ruta, malo in (("iva.percentage", 80), ("iva.percentage", -1), ("delivery_days.default", 0), ("delivery_days.default", 2.5)):
        with pytest.raises(ValueError):
            validar(POR_RUTA[ruta], malo)


def test_textos_largos_y_lineas_se_limpian_y_validan():
    cond = POR_RUTA["conditions.general"]
    assert validar(cond, "  *UNO  \n*DOS   \n") == "*UNO\n*DOS"
    items = POR_RUTA["condiciones_edificio.items"]
    assert validar(items, [" A {plazo} ", "", "B"]) == ["A {plazo}", "B"]
    for campo, malo in ((cond, ""), (cond, "x" * 3001), (items, []), (items, [""]), (items, "texto"), (items, ["x" * 601])):
        with pytest.raises(ValueError):
            validar(campo, malo)


def test_las_variables_de_las_condiciones_de_edificio_se_controlan():
    items = POR_RUTA["condiciones_edificio.items"]
    assert validar(items, ["{cliente} {obra} {fecha} {plazo}"])
    for malo in ("{clientee}", "{0}", "{cliente", "{}", "{cliente.__class__}"):
        with pytest.raises(ValueError):
            validar(items, [malo])
    # el texto sin variables (empresa) no se controla
    validar(POR_RUTA["company.name"], "D'ANGELO {x}")


@pytest.mark.asyncio
async def test_el_pdf_de_condiciones_usa_lo_editado(client, db_engine, monkeypatch):
    from app.modules.agent.tools import condiciones_tool

    factory = await _sembrar(db_engine, {"condiciones_edificio": {"title": "VIEJO", "header_line": "x", "items": ["a"], "default_plazo": "p"}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {
        "condiciones_edificio.title": "TÍTULO NUEVO", "condiciones_edificio.items": ["Entrega {plazo} para {cliente}"]}})
    assert r.status_code == 200, r.text
    cfg = await _leer(factory)
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)

    class _Q:
        client_name, project = "ACME", "Torre"

    d = condiciones_tool._build_data(_Q(), plazo_override="45 dias")
    assert d["title"] == "TÍTULO NUEVO" and d["items"] == ["Entrega 45 dias para ACME"]


# ─── Vigía (avisos de medidas raras) ───

def test_el_vigia_tiene_su_seccion_y_su_clave_de_primer_nivel():
    assert "vigia" in {s.id for s in SECCIONES}
    assert all(c.ruta.startswith("vigia.") for c in CAMPOS if c.seccion == "vigia")
    assert len([c for c in CAMPOS if c.seccion == "vigia"]) == 22


@pytest.mark.asyncio
async def test_patch_con_m2_min_mayor_que_m2_max_es_422_y_no_guarda(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"vigia": {"ambientes": {"cocina": {"m2_min": 1.5, "m2_max": 8.0, "largo_max": 5.5}}}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {"vigia.ambientes.cocina.m2_min": 9, "discount.imported_percentage": 7}})
    assert r.status_code == 422
    assert "vigia.ambientes.cocina.m2_min" in r.json()["detail"]["errores"]
    cfg = await _leer(factory)
    assert cfg["vigia"]["ambientes"]["cocina"]["m2_min"] == 1.5 and "discount" not in cfg   # no guardó nada, ni lo válido


@pytest.mark.asyncio
async def test_patch_con_profundidad_min_mayor_que_max_es_422(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"vigia": {"profundidad_min": 0.2, "profundidad_max": 1.4}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {"vigia.profundidad_max": 0.1}})
    assert r.status_code == 422 and "vigia.profundidad_max" in r.json()["detail"]["errores"]
    assert (await _leer(factory))["vigia"]["profundidad_max"] == 1.4


@pytest.mark.asyncio
async def test_patch_del_vigia_valido_guarda(client, db_engine, monkeypatch):
    factory = await _sembrar(db_engine, {"vigia": {"ambientes": {"cocina": {"m2_min": 1.5, "m2_max": 8.0, "largo_max": 5.5}}}})
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    r = await client.patch("/api/config/campos", json={"cambios": {"vigia.ambientes.cocina.m2_max": 10}})
    assert r.status_code == 200, r.text
    assert (await _leer(factory))["vigia"]["ambientes"]["cocina"]["m2_max"] == 10


@pytest.mark.asyncio
async def test_el_interruptor_de_la_pantalla_por_ambiente_se_guarda_y_la_llave_lo_lee(client, db_engine, monkeypatch):
    base = {"contexto_por_ambiente": {"vista_por_ambientes": False, "obra_por_defecto": "{cliente} - {localidad}"}}
    factory = await _sembrar(db_engine, base)
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)

    r = await client.patch("/api/config/campos", json={"cambios": {"contexto_por_ambiente.vista_por_ambientes": True}})
    assert r.status_code == 200, r.text
    cfg = await _leer(factory)
    assert cfg["contexto_por_ambiente"]["vista_por_ambientes"] is True
    assert cfg["contexto_por_ambiente"]["obra_por_defecto"] == "{cliente} - {localidad}"   # lo demás intacto
