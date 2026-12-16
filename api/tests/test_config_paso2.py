"""Paso 2: los datos obligatorios y las reglas de ambientes se editan en Configuración y el Paso 2 los respeta."""
import copy
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import company_config
from app.modules.config_ui.campos import CAMPOS, POR_RUTA, SECCIONES, validar
from app.modules.quote_engine import context_requirements as cr

_CTX = {"client_name": "Cliente", "project": "Obra", "material": "Silestone Blanco Norte", "localidad": "Rosario"}


@pytest.fixture(autouse=True)
def _sin_catalogo(monkeypatch):
    monkeypatch.setattr(cr, "_material_valido", lambda n: True)
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: True)


def _config_viva(monkeypatch, cfg):
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)


def test_los_campos_del_paso2_tienen_su_seccion_y_el_valor_de_siempre(monkeypatch):
    _config_viva(monkeypatch, {})   # sin config: lo que lee el Paso 2 es el respaldo
    nuevos = [c for c in CAMPOS if c.seccion == "paso2"]
    assert len(nuevos) == 21 and "paso2" in {s.id for s in SECCIONES}
    assert cr.por_ambiente_desde() == POR_RUTA["contexto.por_ambiente_desde"].defecto == 2
    assert cr.zocalo_excluye_piezas() == POR_RUTA["contexto.zocalo_excluye_piezas"].defecto == ["isla", "pata"]
    for campo in ("anafe", "pileta", "zocalo"):
        assert cr.campos_config()[campo]["obligatorio"] is POR_RUTA[f"contexto.campos.{campo}.obligatorio"].defecto is True
    assert POR_RUTA["contexto.bloqueo_activo"].defecto is False and POR_RUTA["contexto.pileta_qty_max"].defecto == 4


def test_los_numeros_del_paso2_son_enteros_y_con_limites():
    for ruta, malo in (("contexto.por_ambiente_desde", 1), ("contexto.por_ambiente_desde", 2.5), ("contexto.pileta_qty_max", 0),
                       ("contexto.pileta_qty_max", 11), ("contexto.zocalo_excluye_piezas", [])):
        with pytest.raises(ValueError):
            validar(POR_RUTA[ruta], malo)
    assert validar(POR_RUTA["contexto.zocalo_excluye_piezas"], [" Isla", "PATA", "isla"]) == ["isla", "pata"]


def test_si_la_base_solo_trae_obligatorio_la_etiqueta_no_se_pierde(monkeypatch):
    """El PATCH puede crear `contexto.campos.pileta = {"obligatorio": False}` en una base vieja."""
    _config_viva(monkeypatch, {"contexto": {"campos": {"client_name": {"etiqueta": "Cliente", "obligatorio": True},
                                                       "pileta": {"obligatorio": False}}}})
    assert cr.campos_config()["pileta"] == {"etiqueta": "Pileta", "obligatorio": False}
    assert cr.campos_config()["zocalo"]["obligatorio"] is True


@pytest.mark.asyncio
async def test_apagar_un_obligatorio_en_pantalla_cambia_lo_que_pide_el_paso2(client, db_engine, monkeypatch):
    cfg = {"contexto": {"campos": {"client_name": {"etiqueta": "Cliente", "obligatorio": True},
                                   "anafe": {"etiqueta": "Anafe", "obligatorio": True}}}}
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        await s.execute(text("INSERT INTO catalogs (name, content) VALUES ('config', :c)"), {"c": json.dumps(cfg)})
        await s.commit()
    monkeypatch.setattr("app.core.database.AsyncSessionLocal", factory)
    _config_viva(monkeypatch, copy.deepcopy(cfg))
    codigos = lambda: [f["code"] for f in cr.faltantes(_CTX)["faltantes"]]
    assert codigos() == ["falta_anafe", "falta_pileta", "falta_zocalo"]

    r = await client.patch("/api/config/campos", json={"cambios": {
        "contexto.campos.anafe.obligatorio": False, "contexto.campos.pileta.obligatorio": False}})
    assert r.status_code == 200, r.text
    async with factory() as s:
        row = (await s.execute(text("SELECT content FROM catalogs WHERE name='config'"))).first()
    guardada = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert guardada["contexto"]["campos"]["anafe"] == {"etiqueta": "Anafe", "obligatorio": False}   # lo demás del campo queda
    _config_viva(monkeypatch, guardada)
    assert codigos() == ["falta_zocalo"]
