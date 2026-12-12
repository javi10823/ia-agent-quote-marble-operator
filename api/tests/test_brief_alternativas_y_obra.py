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
