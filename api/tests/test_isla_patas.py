"""Patas de isla: las escritas se cargan solas, las que nadie nombró no se preguntan ni se anuncian, y las pedidas
se cobran y sobreviven a confirmar el despiece."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models.quote import Quote
from app.modules.agent.agent import AgentService
from app.modules.agent.router import _extract_calc_pieces_from_dual_read
from app.modules.quote_engine import despiece_summary as ds
from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.pending_questions import detect_pending_questions, patas_escritas, patas_nombradas
from tests.test_despiece_confirm_empty_payload import _quote


@pytest.fixture(autouse=True)
def _sin_modelo(monkeypatch):
    """Confirmar el despiece sigue al modelo: acá el cliente falla antes de salir a la red."""
    import anthropic

    class _Sin:
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, nombre):
            raise RuntimeError("sin modelo en tests")

    monkeypatch.setattr(anthropic, "AsyncAnthropic", _Sin)


async def _run(db_session, qid):
    try:
        async for _ in AgentService().stream_chat(quote_id=qid, messages=[], user_message="[DUAL_READ_CONFIRMED]{}",
                                                  plan_bytes=None, plan_filename=None, db=db_session):
            pass
    except Exception:  # el turno sigue al modelo, que acá no está
        pass


def _isla(ancho=0.9, status="CONFIRMADO", **dual):
    f = lambda v, s="CONFIRMADO": {"valor": v, "status": s}
    return {"sectores": [{"id": "s1", "tipo": "isla", "tramos": [
        {"id": "t1", "descripcion": "Isla", "largo_m": f(1.8), "ancho_m": f(ancho, status), "m2": f(1.62),
         "zocalos": [], "frentin": [], "regrueso": []}]}], **dual}


def _leer(brief="", **extra):
    dr = _isla(**extra)
    dr["pending_questions"] = detect_pending_questions(brief, dr)
    ds.cargar_patas_escritas(dr, [brief] if brief else [])
    return dr


def _patas(dr):
    return [(t["largo_m"]["valor"], t["ancho_m"]["valor"]) for s in dr["sectores"] for t in s["tramos"]
            if t.get("_derived_kind") == "isla_pata"]


def _m2(dr):
    r = calculate_quote({"client_name": "Cliente", "project": "Cocina", "material": "Silestone Blanco Norte", "localidad": "Rosario",
                         "pieces": _extract_calc_pieces_from_dual_read(dr), "plazo": "30 días"})
    assert r["ok"], r
    return r["material_m2"]


def _pregunta(dr):
    return [q["id"] for q in ds.build_despiece_summary(dr)["questions"]]


def test_patas_que_nadie_nombro_no_se_preguntan_ni_se_anuncian():
    dr = _leer("cocina con isla")
    r = ds.build_despiece_summary(dr)
    assert "isla_patas" not in [q["id"] for q in r["questions"]] and _patas(dr) == []
    assert "isla sin patas" in r["assumed"] and not any("patas de" in a for a in r["assumed"])


def test_lectura_vieja_sin_la_marca_se_decide_con_sus_notas():
    dr = _leer()
    for q in dr["pending_questions"]:
        q.pop("nombrada", None)
    assert "isla_patas" not in _pregunta(dr)
    dr["notas_del_plano"] = ["isla con pata lateral derecha"]
    assert "isla_patas" in _pregunta(dr)


def test_la_llave_apagada_pregunta_siempre(monkeypatch):
    monkeypatch.setattr(ds.company_config, "get", lambda path, default=None: {"isla_patas": {"modo": "preguntar", "solo_si_estan_escritas": False}}
                        if path == "despiece_summary.preguntas" else default)
    assert "isla_patas" in _pregunta(_leer())


@pytest.mark.parametrize("brief", ["la isla lleva patas", "isla con pata lateral derecha", "¿patas laterales?"])
def test_patas_nombradas_de_forma_dudosa_se_preguntan_sin_cargar(brief):
    dr = _leer(brief)
    r = ds.build_despiece_summary(dr)
    assert "isla_patas" in [q["id"] for q in r["questions"]] and _patas(dr) == []
    assert "custom" not in [o["value"] for q in r["questions"] if q["id"] == "isla_patas" for o in q["options"]]
    assert "isla sin patas" not in r["assumed"]


@pytest.mark.parametrize("texto", ["isla sin patas", "isla: no lleva patas", "cocina en L, pata de la L 1,80"])
def test_sin_patas_o_pata_de_la_l_no_agrega_ni_pregunta(texto):
    assert not patas_nombradas(texto, {})
    dr = _leer(texto)
    assert _patas(dr) == [] and "isla_patas" not in _pregunta(dr)


def test_lo_que_dice_el_operador_manda_sobre_el_plano():
    assert patas_escritas(["isla sin patas"], {"notas_texto_plano": ["patas laterales"]}) is None
    assert patas_escritas([], {"textos_por_ambiente": {"isla": ["Patas frontal y laterales h = 0,85"]}}) == ("frontal_y_ambos_laterales", 0.85)
    assert patas_escritas("isla con pata frontal, y laterales", {}) is None


@pytest.mark.parametrize("donde", ["brief", "plano"])
def test_patas_escritas_se_cargan_solas_y_se_cobran(donde):
    dr = _leer("isla con patas laterales") if donde == "brief" else _leer(notas_texto_plano=["ISLA", "Patas laterales"])
    assert _patas(dr) == [(0.9, 0.9), (0.9, 0.9)]
    r = ds.build_despiece_summary(dr)
    assert "isla_patas" not in [q["id"] for q in r["questions"]] and "patas de 90 cm" in r["assumed"]
    assert _m2(dr) == pytest.approx(_m2(_isla()) + 1.62)


def test_alto_escrito_se_respeta():
    assert _patas(_leer("isla con pata frontal h = 80 cm")) == [(1.8, 0.8)]


@pytest.mark.parametrize("dibujados, se_agregan", [(1, [(0.9, 0.9)]), (2, [])])
def test_patas_ya_leidas_como_lateral_no_se_duplican(dibujados, se_agregan):
    dr = _isla(notas_texto_plano=["patas laterales"])
    dr["sectores"][0]["tramos"][0]["frentin"] = [{"lado": "lateral", "ml": 0.9, "alto_m": 0.9}] * dibujados
    dr["pending_questions"] = detect_pending_questions("", dr)
    ds.cargar_patas_escritas(dr, [])
    r = ds.build_despiece_summary(dr)
    assert _patas(dr) == se_agregan and "isla_patas" not in [q["id"] for q in r["questions"]]
    assert "isla sin patas" not in r["assumed"]


def test_solo_laterales_con_la_profundidad_del_plano():
    dr = _leer("la isla lleva patas")
    assert ds.apply_pending_answers(dr, [{"id": "isla_patas", "value": "solo_laterales"}]) is None
    assert _patas(dr) == [(0.9, 0.9), (0.9, 0.9)]


@pytest.mark.parametrize("status", ["DUDOSO", "UNANCHORED"])
def test_si_no_se_pueden_armar_la_respuesta_da_error(status):
    dr = _leer("la isla lleva patas", status=status)
    assert ds.apply_pending_answers(dr, [{"id": "isla_patas", "value": "solo_laterales"}]) == "patas_sin_piezas"


def _dibujada(brief, frentin=None, descripcion="Isla"):
    dr = _isla()
    dr["sectores"][0]["tramos"][0].update(descripcion=descripcion, frentin=frentin or [])
    dr["pending_questions"] = detect_pending_questions(brief, dr)
    ds.cargar_patas_escritas(dr, [brief])
    return dr


@pytest.mark.parametrize("lateral", [{"lado": "izq", "ml": 0.9}, {"lado": "lateral", "ml": 0.9}, {"ml": 0.9}])
def test_pata_de_otro_lado_que_la_dibujada_se_cobra(lateral):
    dr = _dibujada("isla con pata frontal", [{**lateral, "alto_m": 0.9}])
    assert _patas(dr) == [(1.8, 0.9)]


def test_se_agregan_solo_los_lados_que_faltan():
    dr = _dibujada("isla con patas frontal y ambos laterales", [{"lado": "lateral", "ml": 0.9, "alto_m": 0.9}])
    assert _patas(dr) == [(1.8, 0.9), (0.9, 0.9)]


def test_la_mesada_que_nombra_patas_no_es_una_pata():
    dr = _dibujada("patas frontal y ambos laterales", descripcion="Isla con patas laterales")
    assert _patas(dr) == [(1.8, 0.9), (0.9, 0.9), (0.9, 0.9)]


def test_pata_dibujada_sin_lado_conocido_se_pregunta():
    dr = _dibujada("isla con pata frontal", [{"ml": 0.5, "alto_m": 0.9}])
    assert _patas(dr) == [] and "isla_patas" in _pregunta(dr)


def test_contestar_no_duplica_la_dibujada():
    dr = _dibujada("la isla lleva patas", [{"lado": "lateral", "ml": 0.9, "alto_m": 0.9}])
    assert "isla_patas" in _pregunta(dr)
    assert ds.apply_pending_answers(dr, [{"id": "isla_patas", "value": "solo_laterales"}]) is None
    assert _patas(dr) == [(0.9, 0.9)]


@pytest.mark.parametrize("brief", ["pata frontal, alto 1.10", "pata frontal, h=1.10", "pata frontal isla h 1.10"])
def test_alto_escrito_despues_de_una_coma_o_de_la_palabra_isla(brief):
    assert patas_escritas(brief, {}) == ("solo_frontal", 1.1)


@pytest.mark.asyncio
@pytest.mark.parametrize("donde", ["despiece", "plano"])
async def test_confirmar_el_despiece_conserva_las_patas(db_session, donde):
    if donde == "plano":
        dr = _leer(notas_texto_plano=["patas laterales"])
    else:
        dr = _leer("la isla lleva patas")
        assert ds.apply_pending_answers(dr, [{"id": "isla_patas", "value": "solo_laterales"}]) is None
    # una corrección a mano sobre la pata también tiene que sobrevivir
    dr["sectores"][0]["tramos"][-1]["ancho_m"]["valor"] = 0.85
    qid = await _quote(db_session, {"dual_read_result": dr})
    await _run(db_session, qid)
    db_session.expire_all()
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    vm = q.quote_breakdown["verified_measurements"]
    assert _patas(vm) == [(0.9, 0.9), (0.9, 0.85)]
    assert _m2(vm) > _m2(_isla()) + 1.5


@pytest.mark.asyncio
async def test_confirmar_el_contexto_no_borra_las_patas_del_plano(db_session):
    qid = await _quote(db_session, {"dual_read_result": _leer(notas_texto_plano=["patas laterales"])})
    async for _ in AgentService().stream_chat(quote_id=qid, messages=[], user_message='[CONTEXT_CONFIRMED]{"answers":[]}',
                                              plan_bytes=None, plan_filename=None, db=db_session):
        pass
    db_session.expire_all()
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    assert _patas(q.quote_breakdown["dual_read_result"]) == [(0.9, 0.9), (0.9, 0.9)]
