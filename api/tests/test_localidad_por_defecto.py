"""La localidad por defecto de Configuración completa el pedido que no la dice, sin pisar la que sí dice."""
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import company_config
from app.models.quote import Quote, QuoteStatus
from app.modules.agent.agent import _extract_column_updates_from_analysis
from app.modules.agent.material_siblings import (
    clonar_para_materiales, localidad_del_pedido, localidad_para_completar, propagar_a_hermanos,
)
from app.modules.quote_engine.calc_preserva import claves_que_sobreviven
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


@pytest.mark.parametrize("texto", [
    "obra en Casilda", "colocación en Pergamino", "flete a Zavalla", "Localidad: Villa Constitución",
    "somos de Alvarez", "el cliente vive en Funes", "colocación en Funes",
])
def test_un_lugar_que_no_es_el_de_defecto_se_pregunta(texto):
    assert localidad_para_completar(texto) is None


@pytest.mark.parametrize("texto", [
    "Cliente: Juan Pérez, mesada de 2 x 0,60", "entrega en calle San Martín 123", "colocación en la cocina",
    "flete a obra", "entrega en 30 días", "obra en Rosario",
])
def test_cliente_calle_o_frase_comun_no_frenan_la_de_defecto(texto):
    assert localidad_para_completar(texto) == "Rosario"


def test_la_de_defecto_no_le_gana_a_la_que_dice_el_pedido():
    bd = {"localidad": "Rosario", "localidad_source": "defecto"}
    ctx = {"data_known": [{"field": "Localidad", "value": "Funes"}]}
    assert localidad_del_pedido("Rosario", bd, ctx) == "Funes"
    assert localidad_del_pedido("Funes", {"localidad": "Funes"}, {}) == "Funes"
    q = _q()
    assert _extract_column_updates_from_analysis({"localidad": "Funes"}, q)["localidad"] == "Funes"
    q = _q(quote_breakdown={"localidad": "Rosario"})
    assert "localidad" not in _extract_column_updates_from_analysis({"localidad": "Funes"}, q)


def test_la_marca_sobrevive_al_calculo():
    assert "localidad_source" in claves_que_sobreviven()


@pytest.mark.asyncio
@pytest.mark.parametrize("mensaje, esperado", [("mesada de cocina", ("Rosario", "defecto")), ("obra en Casilda", (None, None))])
async def test_camino_del_plano_completa_o_pregunta(db_session, monkeypatch, mensaje, esperado):
    from app.modules.agent import agent as agent_mod
    from app.modules.quote_engine import context_analyzer, dual_reader

    async def _lectura(*a, **k):
        return {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": []}]}

    async def _contexto(*a, **k):
        return {"assumptions": [], "pending_questions": []}

    monkeypatch.setattr(dual_reader, "dual_read_crop", _lectura)
    monkeypatch.setattr(context_analyzer, "build_context_analysis", _contexto)
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()

    ok, _ = await agent_mod._run_dual_read(db_session, qid, b"plano", user_message=mensaje, plan_hash="h")
    assert ok
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert (q.localidad, q.quote_breakdown.get("localidad_source")) == esperado


@pytest.mark.parametrize("texto", [
    "la pileta es de apoyo", "la mesada es de granito", "entrega a coordinar", "envío a domicilio",
])
def test_frases_comunes_no_frenan_la_de_defecto(texto):
    assert localidad_para_completar(texto) == "Rosario"


def test_el_recorte_del_cliente_no_borra_la_localidad_que_sigue():
    for texto in ("Cliente: Juan Gómez · Localidad: Funes", "Cliente: Juan Gómez - Localidad: Funes"):
        assert localidad_para_completar(texto) is None, texto


@pytest.mark.asyncio
async def test_el_material_agregado_hereda_la_marca_y_la_localidad_real_la_reemplaza(db_session):
    bd = {"localidad": "Rosario", "localidad_source": "defecto", "project_source": "inferred",
          "ambiente": {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 0}}
    raiz = Quote(id="raiz", client_name="C", project="C - Rosario", material="A", localidad="Rosario",
                 status=QuoteStatus.DRAFT, quote_breakdown=bd, messages=[])
    db_session.add(raiz)
    await db_session.commit()
    (nuevo,) = await clonar_para_materiales(db_session, raiz, ["B"], ambiente=bd["ambiente"])
    await db_session.commit()
    clon = (await db_session.execute(select(Quote).where(Quote.id == nuevo["id"]))).scalar_one()
    assert clon.quote_breakdown.get("localidad_source") == "defecto"

    origen = SimpleNamespace(id="raiz", parent_quote_id=None, quote_breakdown=bd)
    await propagar_a_hermanos(db_session, origen, {"localidad": "Funes"}, {"localidad": "Funes", "ambiente": bd["ambiente"]})
    await db_session.commit()
    await db_session.refresh(clon)
    assert (clon.localidad, clon.project) == ("Funes", "C - Funes")
    assert "localidad_source" not in clon.quote_breakdown


@pytest.mark.asyncio
@pytest.mark.parametrize("estado", [QuoteStatus.DRAFT, QuoteStatus.VALIDATED, QuoteStatus.SENT])
async def test_hermano_ya_calculado_queda_para_recalcular_y_el_emitido_no_se_toca(db_session, estado):
    ambiente = {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 1}
    bd = {"localidad": "Rosario", "localidad_source": "defecto", "mo_items": [{"description": "Flete Rosario"}], "ambiente": ambiente}
    db_session.add(Quote(id="h", parent_quote_id="raiz", quote_kind="obra_material", client_name="C", project="P",
                         material="B", localidad="Rosario", status=estado, quote_breakdown=bd, messages=[]))
    await db_session.commit()
    origen = SimpleNamespace(id="raiz", parent_quote_id=None, quote_breakdown={"ambiente": ambiente})

    await propagar_a_hermanos(db_session, origen, {"localidad": "Funes"}, {"localidad": "Funes", "ambiente": ambiente})
    await db_session.commit()
    h = (await db_session.execute(select(Quote).where(Quote.id == "h"))).scalar_one()
    await db_session.refresh(h)

    if estado == QuoteStatus.DRAFT:
        assert h.localidad == "Funes" and h.quote_breakdown["calculo_desactualizado"] is True
    else:
        assert h.localidad == "Rosario" and "calculo_desactualizado" not in h.quote_breakdown
