"""Ambientes del Paso 2: una sola copia de «lo de siempre» (config.json), editables en pantalla, y la base incompleta no los rompe."""
import json
from pathlib import Path

import pytest

from app.core import company_config
from app.modules.config_ui.campos import CAMPOS, POR_RUTA, validar
from app.modules.quote_engine import context_requirements as cr

_ARCHIVO = json.loads((Path(cr.__file__).resolve().parents[3] / "catalog" / "config.json").read_text(encoding="utf-8"))


def _viva(monkeypatch, cfg):
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)


def test_sin_config_el_resultado_es_el_de_siempre(monkeypatch):
    _viva(monkeypatch, {})
    amb = cr.ambientes_config()
    assert list(amb)[0] == "isla" and amb["isla"]["servicios"] == ["pileta", "anafe"]
    assert amb["cocina"]["sinonimos"] == ["cocina", "barra", "desayunador"]       # «isla» ya no es de la cocina
    assert amb["bano"]["servicios"] == ["pileta", "zocalo"] and amb["quincho"]["servicios"] == ["pileta", "zocalo", "anafe"]
    for texto, esperado in (("cocina", "cocina"), ("isla", "isla"), ("vanitory", "bano"), ("Baño", "bano"), ("lavadero", "lavadero"),
                            ("parrilla", "quincho"), ("terraza", "_otro"), ("", "cocina")):
        assert cr.normalizar_ambiente(texto) == esperado


def test_la_pantalla_y_el_respaldo_comparten_una_sola_copia(monkeypatch):
    _viva(monkeypatch, {})
    assert cr._AMBIENTES_RESPALDO == _ARCHIVO["contexto"]["ambientes"]
    assert cr._AMBIENTES_EXTRA_RESPALDO == _ARCHIVO["ambientes_extra"]
    assert cr._CAMPOS_RESPALDO == {k: v for k, v in _ARCHIVO["contexto"]["campos"].items() if isinstance(v, dict)}
    for c in (c for c in CAMPOS if c.id.startswith("amb_")):
        raiz, *resto = c.ruta.split(".")
        nodo = _ARCHIVO
        for k in [raiz, *resto]:
            nodo = nodo[k]
        assert c.defecto == nodo, c.ruta


def test_una_base_con_un_ambiente_a_medias_no_pierde_etiqueta_ni_servicios(monkeypatch):
    """Guardar `ambientes_extra.isla.sinonimos` sobre una base sin esa clave crea `{isla: {sinonimos: [...]}}`."""
    _viva(monkeypatch, {"ambientes_extra": {"isla": {"sinonimos": ["isla", "península"]}},
                        "contexto": {"ambientes": {"bano": {"sinonimos": ["baño", "toilette"]}}}})
    amb = cr.ambientes_config()
    assert amb["isla"] == {"etiqueta": "Isla", "sinonimos": ["isla", "península"], "servicios": ["pileta", "anafe"]}
    assert amb["bano"]["servicios"] == ["pileta", "zocalo"] and amb["bano"]["etiqueta"] == "Baño"
    assert cr.normalizar_ambiente("península") == "isla"


def test_editar_las_palabras_de_un_ambiente_cambia_como_se_reconoce(monkeypatch):
    _viva(monkeypatch, {"contexto": {"ambientes": {"quincho": {"etiqueta": "Quincho", "sinonimos": ["quincho", "galería"],
                                                               "servicios": ["pileta"]}}}})
    assert cr.normalizar_ambiente("galería") == "quincho" and cr.normalizar_ambiente("parrilla") == "_otro"
    assert cr.ambientes_config()["quincho"]["servicios"] == ["pileta"]


def test_los_servicios_solo_pueden_ser_los_que_el_paso2_sabe_preguntar():
    campo = POR_RUTA["contexto.ambientes.bano.servicios"]
    assert validar(campo, ["Pileta", "zocalo", "pileta"]) == ["pileta", "zocalo"]
    for malo in (["pileta", "ducha"], [], "pileta"):
        with pytest.raises(ValueError):
            validar(campo, malo)
    assert validar(POR_RUTA["ambientes_extra.isla.sinonimos"], ["Isla", "península"]) == ["isla", "península"]
