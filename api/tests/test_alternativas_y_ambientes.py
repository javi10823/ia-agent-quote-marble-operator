"""«X o Y» → una opción por material; el ambiente con otro material fijo va aparte; pieza sin medida no frena."""
import asyncio

import pytest

from app.modules.quote_engine import brief_splitter as bs
from app.modules.quote_engine.material_resolver import resolver_material

G02 = ("Cliente: Romina Scaglia · Ambiente: Cocina, isla y baño · Plazo: 30 dias\n\n"
       "[09:13] Romi: cocina mesada de 3,20 x 0,62 la quiero ver en purastone calacata versaies o en decton entso, todavia no me decido\n"
       "[09:13] Romi: lleva pileta johnson quadra Q71A bajo mesada y anafe de 4\n")
G06 = ("Cliente: Arq. Nadia · Ambiente: Cocina y 2 baños · Plazo:\n\n"
       "para la arq nadia, obra nueva\n"
       "cocina 3 tramos: 2,10 / 1,60 / 0,90 en el cuarzo ese con brillitos, blanco o negro q elija la dueña, pasale los 2\n"
       "baños: 2 mesadas de 1,20 en travertino\n"
       "piletas y griferias las de siempre de ella\n")
G05 = ("Cliente: Arq. Rafael Araya · Ambiente: Cocina con isla y 2 baños · Plazo: 45 dias\n\n"
       "Rafa Araya, casa en zona norte, con colocacion\n"
       "cocina en silestone etter glou:\n L de 2,90 x 0,60 y el otro lado 1,75\n"
       "isla en neolit cement o en silestone ether dusk (cotizar las 2): cuadrada de 1,20, con 2 patas\n"
       "baños x2 iguales en el mismo de la cocina: vanitory 1,10 x 0,48 c/u\n")


def test_con_un_tipeo_en_la_familia_igual_se_reconoce_el_material():
    r = resolver_material("decton entso")
    assert r["candidatos"] and r["candidatos"][0]["nombre"].startswith("DEKTON ENTZO")
    assert resolver_material("silestón blanco norte")["confiable"]


def test_dos_materiales_con_un_tipeo_dan_dos_presupuestos():
    sp = bs.alternativas_split(G02)
    assert sp and [s.material for s in sp.secciones] == ["Purastone Calacatta Versalles-20Mm", "Decton Entso"]
    assert all(s.alternativa for s in sp.secciones)
    assert "Decton Entso" in sp.section_text(1) and "Purastone" not in sp.section_text(1)


def test_el_ambiente_con_otro_material_va_en_su_propio_presupuesto():
    sp = bs.alternativas_split(G06)
    assert sp and len(sp.secciones) == 3
    blanco, negro, banos = sp.secciones
    assert blanco.material == "Blanco con brillitos" and negro.material == "Negro con brillitos"
    assert blanco.alternativa and negro.alternativa and not banos.alternativa
    assert "baños:" not in sp.section_text(0) and "baños:" not in sp.section_text(1)  # los baños no entran a las opciones
    assert "cocina 3 tramos" not in sp.section_text(2) and "travertino" in sp.section_text(2)
    assert "piletas y griferias" in sp.section_text(0) and "piletas y griferias" in sp.section_text(2)  # común a todos
    assert banos.nombre == "Baños"


def test_las_dos_opciones_de_una_seccion_de_la_ia_se_abren():
    async def llm(_numbered):
        return {"comun": [2], "secciones": [
            {"nombre": "Cocina", "material": "Silestone Ether Glow", "lineas": [3, 4]},
            {"nombre": "Isla opción 1", "material": "Neolit Cement", "lineas": [5]},
            {"nombre": "Baños x2", "material": "Silestone Ether Glow", "lineas": [6]},
        ]}

    sp = asyncio.run(bs.split_brief(G05, llm=llm))
    assert sp and [s.material for s in sp.secciones] == [
        "Silestone Ether Glow", "Neolit Cement", "Silestone Ether Dusk", "Silestone Ether Glow"]
    assert [s.alternativa for s in sp.secciones] == [False, True, True, False]
    assert [s.nombre for s in sp.secciones][1:3] == ["Isla opción 1", "Isla opción 2"]
    assert "Dusk" not in sp.section_text(1) and "Cement" not in sp.section_text(2)
    assert "cotizar" not in sp.section_text(1)


def test_sin_alternativas_nada_cambia():
    async def llm(_n):
        return {"comun": [2], "secciones": [{"nombre": "Cocina", "material": "Silestone Blanco Norte", "lineas": [3]},
                                            {"nombre": "Baño", "material": "Purastone Blanco Paloma", "lineas": [4]}]}
    t = ("Cliente: Ana · Ambiente: x · Plazo: 30\n\nobra en rosario\ncocina 2 x 0,6 en silestone blanco norte\n"
         "baño 1 x 0,5 en purastone blanco paloma\n")
    sp = asyncio.run(bs.split_brief(t, llm=llm))
    assert sp and [s.alternativa for s in sp.secciones] == [False, False]


def test_la_linea_de_chips_vacia_se_reconoce():
    assert bs.chip_line_indexes(bs.number_lines(G06)) == [0]


def test_solo_las_opciones_llevan_flete_propio():
    """Las opciones («A o B») cargan su flete; el ambiente fijo (baños en travertino) lo carga el principal."""
    import inspect
    from app.modules.agent import material_siblings as ms

    src = inspect.getsource(ms._build_one)
    assert 'split.textos is None or not section.alternativa' in src
