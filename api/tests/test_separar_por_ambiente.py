"""Un pedido escrito en UN renglón con varios ambientes y varios materiales (el de Javi del 13/12).

«cocina de 2 x 0,60 en silestone blanco norte y un granito blanco, isla de 2 x 1 en mismo material que cocina y
vanitory de 1,20 x 0,55 en mamol carrara y granito uvatuba» tiene que dar 4 presupuestos, con la isla siguiendo a la
cocina, cada ambiente con su pileta/anafe y las sugerencias respetando la familia que dijo el operador."""
import json
from pathlib import Path
from types import SimpleNamespace

from app.modules.quote_engine import brief_splitter as bs
from app.modules.quote_engine import material_atributos as ma
from app.modules.quote_engine.context_requirements import ambientes_config, faltantes, normalizar_ambiente
from app.modules.quote_engine.material_resolver import resolver_material
from app.modules.quote_engine.text_parser import _sectores_por_ambiente

BRIEF = json.loads((Path(__file__).parent / "fixtures_briefs_particulares.json").read_text(encoding="utf-8"))["G07"]


def test_un_renglon_con_tres_ambientes_se_parte_por_ambiente():
    lineas = [l for l in bs.number_lines(BRIEF) if l.strip()]
    assert [l.split()[0] for l in lineas[1:]] == ["cocina", "isla", "vanitory", "con"]


def test_cuatro_presupuestos_con_la_isla_siguiendo_a_la_cocina():
    sp = bs.alternativas_por_linea(BRIEF)
    assert sp and [s.material for s in sp.secciones] == [
        "Silestone Blanco Norte", "Granito Blanco", "Mamol Carrara", "Granito Verde Ubatuba"]
    assert [s.alternativa for s in sp.secciones] == [True] * 4
    for i in (0, 1):  # cocina + isla, con su material
        t = sp.section_text(i)
        assert "isla" in t and "vanitory" not in t and "con colocacion" in t
    for i in (2, 3):  # vanitory solo
        t = sp.section_text(i)
        assert "vanitory" in t and "cocina de" not in t and "isla" not in t


def test_una_linea_con_medidas_sin_material_no_se_adivina():
    t = "cocina de 2 x 0,60 en silestone blanco norte y en dekton kelya\nisla de 2 x 1\nvanitory de 1 x 0,5 en granito negro"
    assert bs.alternativas_por_linea(t) is None


def test_los_demas_pedidos_del_banco_siguen_igual():
    banco = json.loads((Path(__file__).parent / "fixtures_briefs_particulares.json").read_text(encoding="utf-8"))
    for k in ("G01", "G02", "G03", "G04", "G05", "G06"):
        assert bs.alternativas_por_linea(banco[k]) is None, k


def test_granito_blanco_ofrece_solo_granitos():
    r = resolver_material("un granito blanco")
    assert not r["confiable"] and r["candidatos"]
    assert all(c["nombre"].startswith("GRANITO") for c in r["candidatos"]), r["candidatos"]
    assert all("BLANCO" in c["nombre"] for c in r["candidatos"][:2])


def test_mamol_carrara_ofrece_los_dos_carrara():
    r = resolver_material("mamol carrara")
    assert {c["nombre"] for c in r["candidatos"]} == {"MARMOL CARRARA CD", "MARMOL CARRARA EXTRA"}


def test_silver_es_gris_no_blanco():
    assert ma.deducir("GRANITO SILVER GREY LETHER - 2 ESP", "granito")["color"] != "blanco"


def test_la_familia_dicha_viene_en_el_pedido():
    assert ma.pide_atributos("granito blanco")["familia"] == "granito"
    assert ma.pide_atributos("blanco liso")["familia"] is None


def test_la_isla_es_un_ambiente_aparte_con_pileta_y_anafe_sin_zocalo():
    cfg = ambientes_config()
    assert normalizar_ambiente("Mesada isla") == "isla" and normalizar_ambiente("Mesada cocina") == "cocina"
    assert cfg["isla"]["servicios"] == ["pileta", "anafe"]
    assert "isla" not in cfg["cocina"]["sinonimos"]


def _tramo(desc, **k):
    return {"descripcion": desc, "m2": {"valor": 1.0}, "zocalos": [], **k}


def test_sectores_por_nombre_de_pieza():
    tr = [_tramo("Mesada cocina"), _tramo("Mesada isla")]
    sec = _sectores_por_ambiente(tr, 2.0)
    assert [s["tipo"] for s in sec] == ["cocina", "isla"]
    sec = _sectores_por_ambiente([_tramo("Vanitory")], 1.0)
    assert [s["tipo"] for s in sec] == ["bano"]
    sec = _sectores_por_ambiente([_tramo("M1 mesada"), _tramo("M2 mesada")], 2.0)
    assert [s["tipo"] for s in sec] == ["cocina"]  # sin nombre claro, el sector único de siempre


def _quote_con(tramos):
    sec = _sectores_por_ambiente(tramos, 3.0)
    return SimpleNamespace(quote_breakdown={"dual_read_result": {"sectores": sec}}, client_name="X", project="p",
                           material="Silestone Blanco Norte", localidad="Rosario", anafe=False, pileta=None, colocacion=True)


def test_cocina_e_isla_preguntan_pileta_y_anafe_por_cada_una():
    from app.modules.quote_engine.context_requirements import contexto_desde_quote

    f = faltantes(contexto_desde_quote(_quote_con([_tramo("Mesada cocina"), _tramo("Mesada isla")])))["faltantes"]
    pares = {(x["campo"], x.get("ambiente")) for x in f}
    assert {("pileta", "cocina"), ("zocalo", "cocina"), ("anafe", "cocina"), ("pileta", "isla"), ("anafe", "isla")} <= pares
    assert ("zocalo", "isla") not in pares


def test_un_vanitory_solo_no_pregunta_anafe():
    from app.modules.quote_engine.context_requirements import contexto_desde_quote

    f = faltantes(contexto_desde_quote(_quote_con([_tramo("Vanitory")])))["faltantes"]
    assert "anafe" not in {x["campo"] for x in f}


async def test_split_brief_no_necesita_a_la_ia_para_este_pedido():
    import pytest

    async def _sin_ia(_):
        raise AssertionError("no tenía que llamar a la IA")

    sp = await bs.split_brief(BRIEF, llm=_sin_ia)
    assert sp and len(sp.secciones) == 4
