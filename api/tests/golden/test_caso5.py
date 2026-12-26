"""Caso 5 (bug #4): «12 mesadas … cada una con pileta y anafe». Ver esperados/caso5.py.

El modelo (cassette) lee quantity 12 y después, al calcular, se equivoca y pasa pileta_qty 1 (error realista)."""
import pytest

from tests.golden import flujo as F
from tests.golden.esperados import caso5 as E
from tests.golden.procedencia import piezas_guardadas


async def _correr(client, brief, monkeypatch):
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, brief)
    ped = await F.pedido(client, raiz)
    qid = F.letras(ped)["A"]
    r = await F.confirmar_paso2(client, raiz, E.PASO2)
    assert r.status_code == 200, r.text
    await F.confirmar_contexto(client, [qid])
    antes = await F.piezas(client, qid)
    await F.calcular(client, [qid])
    return ped, qid, antes


async def test_5a_doce_mesadas_son_doce_unidades_doce_piletas_y_doce_anafes(client, golden, mundo, monkeypatch, db_engine):
    golden("caso5a")
    ped, qid, antes = await _correr(client, E.BRIEF, monkeypatch)
    assert ped["datos"]["obra"]["valor"] == "Edificio Prueba"
    bd = await F.bd_de(db_engine, qid)
    (tramo,) = [t for s in bd["dual_read_result"]["sectores"] for t in s["tramos"]]
    assert tramo["quantity"] == 12 and tramo["largo_m"]["valor"] == 1.5 and tramo["ancho_m"]["valor"] == 0.6
    assert tramo["m2"]["valor"] == pytest.approx(10.8)                           # 12 × 0,90
    assert [(p["description"], p["largo"], p["dim2"], p["quantity"]) for p in bd["piece_details"]] == [("Mesada cocina (×12)", 1.5, 0.6, 12)]  # como el despiece: «(×12)»
    assert [r for _t, r, *_ in antes] == ["Mesada cocina (×12)"]
    assert bd["material_m2"] == pytest.approx(10.8)
    a = await F.calculo(client, qid)
    assert F.linea(a, "GRANITO")["qty"] == pytest.approx(10.8)
    assert F.linea(a, "pegado pileta")["qty"] == 12            # el modelo pasó pileta_qty 1: manda «cada una con pileta»
    assert F.linea(a, "anafe")["qty"] == 12
    assert bd["pileta_qty"] == 12 and bd["anafe_qty"] == 12


async def test_5b_una_sola_mesada_es_una_pileta_y_un_anafe(client, golden, mundo, monkeypatch, db_engine):
    golden("caso5b")
    _ped, qid, _antes = await _correr(client, E.BRIEF_UNA, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    (tramo,) = [t for s in bd["dual_read_result"]["sectores"] for t in s["tramos"]]
    assert tramo["quantity"] == 1 and tramo["m2"]["valor"] == pytest.approx(0.9)
    a = await F.calculo(client, qid)
    assert F.linea(a, "GRANITO")["qty"] == pytest.approx(0.9)
    assert F.linea(a, "pegado pileta")["qty"] == 1 and F.linea(a, "anafe")["qty"] == 1


async def test_5c_hoy_la_palabra_edificio_en_un_brief_de_texto_no_activa_el_modo_edificio(client, golden, mundo, monkeypatch, db_engine):
    """MIDE LO QUE PASA HOY (decisión del dueño: no se agrega detección). Cuando exista, este test debe cambiar a propósito:
    el edificio llevaría colocación 0, MO ÷ 1,05 y flete por cantidad de piezas (CLAUDE.md, Edificios)."""
    golden("caso5a")
    _ped, qid, _antes = await _correr(client, E.BRIEF, monkeypatch)
    bd = await F.bd_de(db_engine, qid)
    assert bd["is_edificio"] is False
    a = await F.calculo(client, qid)
    assert F.linea(a, "Colocación") is not None            # un edificio real no la llevaría
