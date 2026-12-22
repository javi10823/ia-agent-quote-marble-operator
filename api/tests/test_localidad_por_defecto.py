"""La localidad por defecto de Configuración completa el pedido que no la dice, sin pisar la que sí dice."""
from types import SimpleNamespace

from app.core import company_config
from app.modules.agent.material_siblings import localidad_para_completar
from app.modules.quote_engine.pedido import aplicar_datos, armar_pedido


def _q(**kw):
    base = dict(id="q1", client_name="PRUEBA", project="", material=None, localidad="Rosario",
                client_phone=None, client_email=None, parent_quote_id=None, total_ars=None, total_usd=None,
                status="draft", quote_breakdown={"ambiente": {"clave": "cocina", "nombre": "Cocina"},
                                                 "localidad": "Rosario", "localidad_source": "defecto"})
    base.update(kw)
    return SimpleNamespace(**base)


def test_sin_localidad_en_el_pedido_usa_la_de_configuracion():
    assert localidad_para_completar("") == "Rosario"
    assert localidad_para_completar("mesada de 2 x 0,60 en granito") == "Rosario"


def test_respeta_lo_que_edita_el_taller(monkeypatch):
    original = company_config.get
    monkeypatch.setattr(company_config, "get",
                        lambda ruta, d=None: "funes" if ruta == "defaults.localidad_por_defecto" else original(ruta, d))
    assert localidad_para_completar("") == "Funes"


def test_si_el_texto_nombra_otra_zona_no_la_pisa():
    assert localidad_para_completar("colocación en Funes") is None
    assert localidad_para_completar("colocación en Rosario") == "Rosario"


def test_la_pantalla_la_marca_y_al_editarla_deja_de_estar_marcada():
    q = _q()
    assert armar_pedido([q], "q1")["datos"]["localidad_por_defecto"] is True
    cambios = aplicar_datos([q], {"localidad": "Funes"})["q1"]
    assert "localidad_source" not in cambios["bd"]
