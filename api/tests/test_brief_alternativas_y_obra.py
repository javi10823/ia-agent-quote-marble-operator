"""Brief de Javi 11/12: mismas piezas en dos materiales, ambiente como obra, pileta integrada."""
import asyncio

from app.modules.agent.agent import _extract_quote_info
from app.modules.quote_engine.brief_analyzer import _analyze_regex_fallback
from app.modules.quote_engine.brief_splitter import alternativas_split, split_brief

BRIEF = (
    "Cliente: Javier Cliente · Ambiente: Cocina · Plazo: 3 semanas\r\n\r\n"
    "mesada de 1,20 x 0,60 en silestone blanco norte y en marmol carrara, tiene pileta integrada "
    "tiene agujero de anafe la obra es en rosario mas una isla de 2,20 x1 metro"
).replace("\r\n", "\n")


def test_dos_materiales_para_las_mismas_piezas_arma_un_brief_por_material():
    sp = alternativas_split(BRIEF)
    assert sp is not None and [s.material for s in sp.secciones] == ["Silestone Blanco Norte", "Marmol Carrara"]
    t0, t1 = sp.section_text(0), sp.section_text(1)
    for t in (t0, t1):  # las dos piezas van en cada presupuesto
        assert "1,20 x 0,60" in t and "isla de 2,20 x1 metro" in t and t.startswith("Cliente: Javier Cliente")
    assert "carrara" not in t0.lower() and "silestone" not in t1.lower()
    assert "en silestone blanco norte," in t0.lower() and "en marmol carrara," in t1.lower()


def test_split_brief_usa_alternativas_sin_llamar_a_la_ia():
    async def boom(_):
        raise AssertionError("no debía llamar a la IA")
    sp = asyncio.run(split_brief(BRIEF, llm=boom))
    assert sp is not None and len(sp.secciones) == 2


def test_materiales_en_lugares_distintos_no_son_alternativas():
    texto = "Cocina en Silestone Blanco Norte: mesada 3,20 x 0,62.\nLavadero en Granito Gris Mara: mesada 1,60 x 0,60"
    assert alternativas_split(texto) is None


def test_un_solo_material_no_se_separa():
    assert alternativas_split("mesada de 1,20 x 0,60 en silestone blanco norte") is None


def test_obra_es_el_ambiente_del_chip_y_no_una_frase_del_brief():
    assert _extract_quote_info(BRIEF)["project"] == "Cocina"


def test_obra_explicita_le_gana_al_chip():
    msg = "Cliente: X · Ambiente: Cocina\n\nObra: Casa Laprida, mesada 1,20 x 0,60 en silestone blanco norte"
    assert _extract_quote_info(msg)["project"].lower().startswith("casa laprida")


def test_sin_anafe_no_cuenta_como_anafe_mencionado():
    for txt in ("pileta empotrada, SIN anafe", "mesada 1,20 x 0,60 no lleva anafe", "sin agujero de anafe"):
        r = _analyze_regex_fallback(txt)
        assert r["anafe_mentioned"] is False and r["anafe_count"] == 0, txt
    r = _analyze_regex_fallback("mesada 1,20 x 0,60 con anafe")
    assert r["anafe_mentioned"] is True and r["anafe_count"] is None


def test_localidades_escritas_como_las_escribe_un_operador_encuentran_su_flete():
    from app.modules.quote_engine.calculator import _find_flete
    for txt in ("Roldán", "roldan", "Pueblo Esther", "Gral Lagos", "cap. bermudez", "Rosario centro", "Funes"):
        assert _find_flete(txt).get("found"), txt
    assert not _find_flete("Venado Tuerto").get("found")  # una zona sin flete sigue sin inventarse


def test_tres_alternativas_con_material_suelto_arman_tres_presupuestos():
    t = "Cliente: A · Ambiente: Cocina · Plazo: 2 semanas\n\ncotizar cocina en granito gris mara, negro brasil o silestone blanco norte, mesada 3 x 0,62"
    sp = alternativas_split(t)
    assert sp is not None and [x.material for x in sp.secciones] == ["Granito Gris Mara Extra 2 Esp", "Granito Negro Brasil Extra", "Silestone Blanco Norte"]
    assert all("3 x 0,62" in sp.section_text(i) for i in range(3))


def test_parrafo_largo_con_sectores_se_parte_para_poder_separarlo():
    from app.modules.quote_engine.brief_splitter import number_lines
    t = ("Cliente: B · Ambiente: Cocina\n\ncocina granito negro brasil mesada 1.9x.62 y 2,35 x 0,62 con pileta bajo mesada que pone el cliente; "
         "quincho en gris mara mesada parrilla 230x65 cm, mesada 1,2x0,65 con pileta de apoyo en el quincho que va aparte de todo lo demas.")
    assert len(number_lines(t)) >= 4


def test_material_no_arrastra_la_descripcion_de_la_pieza():
    for txt, esperado in (
        ("Cliente: Perez\nmesada en silestone blanco zeus mesada 2 de 1,5 x 0,6", "silestone blanco zeus"),
        ("Cliente: Perez\npurastone statuario mesada con pileta", "purastone statuario"),
    ):
        assert _extract_quote_info(txt)["material"].lower().startswith(esperado), txt
        assert "mesada" not in _extract_quote_info(txt)["material"].lower().replace("mesada en", "")


def test_sin_anafe_solo_si_todas_las_menciones_lo_niegan():
    assert _analyze_regex_fallback("cocina con anafe; quincho sin anafe")["anafe_count"] is None
    assert _analyze_regex_fallback("cocina con anafe; quincho sin anafe")["anafe_mentioned"] is True
    for txt in ("mesada 1,2 x 0,6 anafe: no", "anafe NO lleva", "anafe no"):
        assert _analyze_regex_fallback(txt)["anafe_count"] == 0, txt


def test_material_de_la_tercera_alternativa_no_se_come_la_mesada_siguiente():
    t = "Cliente: A · Ambiente: Cocina\n\ncotizar en granito gris mara, negro brasil o silestone blanco norte\nmesada en L: 2,50 x 0,62"
    sp = alternativas_split(t)
    assert [x.material for x in sp.secciones][-1] == "Silestone Blanco Norte"
    assert "mesada en L" in sp.section_text(0)


def test_alternativas_llevan_su_propio_flete():
    import inspect
    from app.modules.agent import material_siblings
    assert "split.textos is None" in inspect.getsource(material_siblings)


def test_anafe_no_se_exige_si_el_presupuesto_no_tiene_cocina():
    from types import SimpleNamespace as NS
    from app.modules.quote_engine.context_requirements import contexto_desde_quote
    bano = NS(quote_breakdown={"dual_read_result": {"sectores": [{"tipo": "baño"}]}}, anafe=False)
    cocina = NS(quote_breakdown={"dual_read_result": {"sectores": [{"tipo": "cocina"}]}}, anafe=False)
    assert contexto_desde_quote(bano)["anafe"] is False
    assert contexto_desde_quote(cocina)["anafe"] is None


def test_encabezado_con_dos_materiales_se_reparte_a_cada_seccion():
    from app.modules.quote_engine.brief_splitter import build_split, number_lines
    t = ("Cliente: C · Ambiente: Obra\n\ncocina y lavadero en silestone blanco norte, baños en marmol carrara:\n"
         "cocina mesada 2,50 x 0,62\nlavadero 1,30 x 0,60\nbaño principal vanitory 1,40 x 0,52")
    L = number_lines(t)
    sp = build_split(L, {"comun": [], "secciones": [
        {"nombre": "Cocina y lavadero", "material": "Silestone Blanco Norte", "lineas": [2, 3, 4]},
        {"nombre": "Baños", "material": "Marmol Carrara", "lineas": [5]},
    ]})
    assert sp is not None
    t0, t1 = sp.section_text(0), sp.section_text(1)
    assert "silestone" in t0.lower() and "carrara" not in t0.lower() and "2,50 x 0,62" in t0
    assert "carrara" in t1.lower() and "silestone" not in t1.lower() and "vanitory" in t1


def test_negro_brasil_despues_de_silestone_es_granito_no_silestone():
    from app.modules.quote_engine.brief_splitter import alternativas_split

    sp = alternativas_split(
        "Cliente: pepe · Ambiente: cocina · Plazo: 1 mes\n\nmesada de 2,50 x 0,60 e isla de 2,20 x 1 metro "
        "en silestone blanco norte y en negro brasil con pileta integrada con anafe en rosario con colocacion"
    )
    assert [s.material for s in sp.secciones] == ["Silestone Blanco Norte", "Granito Negro Brasil Extra"]
