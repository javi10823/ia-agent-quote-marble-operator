"""Paso 2: qué datos de contexto faltan antes de dejar pasar al despiece."""
from types import SimpleNamespace

import pytest

from app.modules.quote_engine import context_requirements as cr


@pytest.fixture(autouse=True)
def _sin_config_ni_catalogo(monkeypatch):
    real = {"defaults.colocacion_particulares": True, "delivery_days.display": "30 dias desde la toma de medidas",
            "defaults.forma_pago": "Contado"}
    monkeypatch.setattr(cr.company_config, "get", lambda p, d=None: real.get(p, d))
    monkeypatch.setattr(cr, "_material_valido", lambda n: n.lower() == "silestone blanco norte")
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: n.lower() in ("rosario", "funes"))


def _ctx(**kw):
    base = {"client_name": "Cliente", "project": "Obra", "material": "Silestone Blanco Norte",
            "localidad": "Rosario", "anafe": False, "pileta": "Empotrada", "zocalo": "No lleva"}
    base.update(kw)
    return base


def _codes(r):
    return [f["code"] for f in r["faltantes"]]


def test_completo_pasa_y_los_valores_del_taller_se_informan():
    r = cr.faltantes(_ctx())
    assert r["ok"] and r["faltantes"] == []
    assert {d["campo"] for d in r["por_defecto"]} == {"colocacion", "plazo", "forma_pago", "tipo_obra"}
    assert all(d["origen"] == "regla del taller" for d in r["por_defecto"])


def test_caso_real_sin_material_ni_localidad_ni_anafe_no_pasa():
    r = cr.faltantes(_ctx(material=None, localidad=None, anafe=None))
    assert not r["ok"]
    assert _codes(r) == ["falta_material", "falta_localidad", "falta_anafe"]  # pileta y zócalo vienen en _ctx


@pytest.mark.parametrize("vacio", ["", "   ", "N/A", "null", None])
def test_vacios_disfrazados_cuentan_como_falta(vacio):
    assert "falta_material" in _codes(cr.faltantes(_ctx(material=vacio)))


def test_anafe_no_es_lo_mismo_que_sin_contestar():
    assert cr.faltantes(_ctx(anafe=False))["ok"]  # «no lleva» es una respuesta
    assert "falta_anafe" in _codes(cr.faltantes(_ctx(anafe=None)))


def test_material_fuera_del_catalogo_y_localidad_sin_flete():
    r = cr.faltantes(_ctx(material="Marmol inventado", localidad="Marte"))
    assert _codes(r) == ["material_no_en_catalogo", "localidad_sin_flete"]


def test_cliente_y_obra_son_obligatorios():
    assert _codes(cr.faltantes(_ctx(client_name="", project=None))) == ["falta_client_name", "falta_project"]


def test_lo_que_ya_tiene_valor_no_se_marca_por_defecto():
    r = cr.faltantes(_ctx(colocacion=False, forma_pago="50% anticipo"))
    assert "colocacion" not in {d["campo"] for d in r["por_defecto"]}
    assert "forma_pago" not in {d["campo"] for d in r["por_defecto"]}


def test_la_config_decide_que_bloquea(monkeypatch):
    cfg = {"contexto.campos": {"material": {"etiqueta": "Material", "obligatorio": False},
                               "pileta": {"etiqueta": "Pileta", "obligatorio": False},
                               "zocalo": {"etiqueta": "Zócalo", "obligatorio": False},
                               "forma_pago": {"etiqueta": "Forma de pago", "obligatorio": True}}}
    monkeypatch.setattr(cr.company_config, "get", lambda p, d=None: cfg.get(p, d))
    r = cr.faltantes({"client_name": "x"})
    assert _codes(r) == ["falta_forma_pago"]


def test_sin_dict_no_rompe():
    assert not cr.faltantes(None)["ok"]


def test_contexto_desde_quote_lee_columnas_y_breakdown():
    q = SimpleNamespace(client_name="C", project="P", material=None, localidad=None, anafe=False, colocacion=None,
                        quote_breakdown={"material_name": "Silestone Blanco Norte", "localidad": "Funes", "anafe": False,
                                       "pileta": "Empotrada", "zocalo": "No lleva"})
    ctx = cr.contexto_desde_quote(q)
    assert ctx["material"] == "Silestone Blanco Norte" and ctx["localidad"] == "Funes" and ctx["anafe"] is False
    assert cr.faltantes(ctx)["ok"]


def test_columna_anafe_en_false_sin_breakdown_es_sin_contestar():
    q = SimpleNamespace(client_name="C", project="P", material="m", localidad="l", anafe=False, colocacion=False, quote_breakdown={})
    assert cr.contexto_desde_quote(q)["anafe"] is None
    q.anafe = True
    assert cr.contexto_desde_quote(q)["anafe"] is True


def test_respaldo_y_catalogo_real_tienen_los_mismos_campos():
    import json
    from pathlib import Path

    cfg = json.loads((Path(__file__).parent.parent / "catalog" / "config.json").read_text())["contexto"]["campos"]
    assert set(cfg) == set(cr._CAMPOS_RESPALDO)
    for k, v in cr._CAMPOS_RESPALDO.items():
        assert bool(cfg[k].get("obligatorio")) == bool(v.get("obligatorio")), k


def test_pileta_y_zocalo_son_obligatorios_aunque_la_config_guardada_no_los_tenga(monkeypatch):
    """La config de producción es una copia vieja sin esos dos campos: igual se piden."""
    cfg = {"contexto.campos": {"client_name": {"etiqueta": "Cliente", "obligatorio": True}}}
    monkeypatch.setattr(cr.company_config, "get", lambda p, d=None: cfg.get(p, d))
    assert _codes(cr.faltantes({"client_name": "x"})) == ["falta_pileta", "falta_zocalo"]


def test_pileta_y_zocalo_traducen_la_respuesta_del_operador():
    assert cr.pileta_a_codigo("Apoyo") == ("apoyo", "De apoyo")
    assert cr.pileta_a_codigo("integrada") == ("integrada", "Integrada")
    assert cr.pileta_a_codigo("Integrada a 45") == cr.pileta_a_codigo("integrada_a45") == ("integrada_a45", "Integrada a 45")
    assert cr.pileta_a_codigo("integrada desague oculto") == ("integrada_desague_oculto", "Integrada desagüe oculto")
    assert cr.pileta_a_codigo("Empotrada") == ("empotrada_cliente", "Empotrada")
    assert cr.pileta_a_codigo("Johnson doble") == ("empotrada_johnson", "Johnson")
    assert cr.pileta_a_codigo("No lleva") == (None, "No lleva")
    assert cr.zocalo_lleva("Sí, 7 cm") == (True, 0.07)
    assert cr.zocalo_lleva("Sí") == (True, None)
    assert cr.zocalo_lleva("No lleva") == (False, None)


def test_zocalo_si_agrega_el_trasero_a_cada_mesada_menos_la_isla():
    bd = {"dual_read_result": {"sectores": [{"tramos": [
        {"descripcion": "Mesada", "largo_m": {"valor": 2.5}, "quantity": 1, "zocalos": []},
        {"descripcion": "Isla", "largo_m": {"valor": 2.2}, "quantity": 1, "zocalos": []},
    ], "m2_total": {"valor": 3.7}}]}}
    cr.aplicar_zocalo_trasero(bd, 0.06)
    t = bd["dual_read_result"]["sectores"][0]["tramos"]
    assert t[0]["zocalos"][0]["ml"] == 2.5 and t[0]["zocalos"][0]["alto_m"] == 0.06 and t[1]["zocalos"] == []
    assert bd["dual_read_result"]["sectores"][0]["m2_total"]["valor"] == 3.85
