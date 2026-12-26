"""El brief complejo de referencia (3 materiales) se separa en 3 briefs sin perder ni repetir ninguna línea."""
import asyncio

from app.modules.quote_engine.brief_splitter import (
    build_split, material_mentions, might_have_several_materials, number_lines, split_brief,
)

CHIPS = "Cliente: Estudio Prueba - Arq. Laura Test · Ambiente: cocina con isla, lavadero y baño suite · Plazo: 30 días"
BRIEF = """Obra en Funes (casa nueva). Con colocación y flete a Funes. Descuento 5% arquitecta.

COCINA en Silestone Blanco Norte 20mm:
- Mesada tramo 1: 3,20 x 0,62
- Alzada corrida 3,20 x 0,60 con 2 tomas de corriente
- Pileta Johnson Luxor S171 bajo mesada (agujero y pegado) y anafe (1 agujero)

LAVADERO en Granito Gris Mara:
- Mesada 1,60 x 0,60 con zócalo 1,60 x 0,10
- Pileta Johnson O340L empotrada

BAÑO SUITE en Purastone Blanco Paloma 20mm:
- Mesada 1,40 x 0,50 con zócalo 1,40 x 0,10 y faldón 1,40 x 0,15
- Bacha de apoyo (agujero)"""
TEXT = CHIPS + "\n\n" + BRIEF
LINES = number_lines(TEXT)


def _idx(fragment):
    return next(i for i, l in enumerate(LINES) if fragment in l)


def _ok_data():
    c, l, b = _idx("COCINA"), _idx("LAVADERO"), _idx("BAÑO SUITE")
    return {
        "comun": [_idx("Obra en Funes")],
        "secciones": [
            {"nombre": "Cocina", "material": "Silestone Blanco Norte 20mm", "lineas": list(range(c, l - 1))},
            {"nombre": "Lavadero", "material": "Granito Gris Mara", "lineas": list(range(l, b - 1))},
            {"nombre": "Baño suite", "material": "Purastone Blanco Paloma 20mm", "lineas": list(range(b, len(LINES)))},
        ],
    }


def test_el_filtro_barato_detecta_varios_materiales():
    assert might_have_several_materials(TEXT)
    assert not might_have_several_materials("Mesada de 2 x 0,6 en Silestone Blanco Norte, con zócalo")
    assert not might_have_several_materials("Granito Gris Mara, mesada 2 x 0,6")
    m = " | ".join(material_mentions(TEXT))
    assert "silestone blanco norte" in m and "granito gris mara" in m and "purastone blanco paloma" in m


def test_se_arma_un_brief_por_material_sin_perder_lineas():
    sp = build_split(LINES, _ok_data())
    assert sp is not None and [s.material for s in sp.secciones] == [
        "Silestone Blanco Norte 20mm", "Granito Gris Mara", "Purastone Blanco Paloma 20mm"]
    cocina, lavadero, bano = (sp.section_text(i) for i in range(3))
    # Cada brief lleva los chips, lo común y SU sector, y nada de los otros.
    for t in (cocina, lavadero, bano):
        assert t.startswith(CHIPS + "\n\n") and "flete a Funes" in t and "Descuento 5%" in t
    assert "Luxor S171" in cocina and "O340L" not in cocina and "apoyo" not in cocina
    assert "O340L" in lavadero and "Luxor" not in lavadero and "faldón" not in lavadero
    assert "apoyo" in bano and "faldón 1,40 x 0,15" in bano and "Silestone" not in bano
    # Ninguna línea con texto se pierde ni queda en dos presupuestos.
    texto = [l for l in LINES if l.strip()]
    for l in texto:
        en = sum(l in t.split("\n") for t in (cocina, lavadero, bano))
        assert en in (1, 3), l                       # 1 = su sector · 3 = común a toda la obra


def test_si_la_ia_deja_una_linea_afuera_no_se_separa():
    data = _ok_data()
    data["secciones"][1]["lineas"].pop()             # se «olvida» la pileta del lavadero
    assert build_split(LINES, data) is None


def test_una_linea_repetida_queda_en_el_primer_grupo():
    data = _ok_data()
    data["secciones"][1]["lineas"].append(_idx("Luxor S171"))   # la IA la pone también en el lavadero
    sp = build_split(LINES, data)
    assert sp is not None and "Luxor" in sp.section_text(0) and "Luxor" not in sp.section_text(1)


def test_con_una_sola_seccion_o_basura_no_se_separa():
    data = _ok_data()
    assert build_split(LINES, {"comun": data["comun"], "secciones": data["secciones"][:1]}) is None
    assert build_split(LINES, None) is None
    assert build_split(LINES, {"secciones": "x"}) is None
    assert build_split(LINES, {"comun": [999, -1, "a"], "secciones": []}) is None


def test_split_brief_con_la_ia_simulada_y_los_casos_de_borde():
    async def ia_ok(_numbered):
        return _ok_data()

    async def ia_rota(_numbered):
        raise RuntimeError("sin red")

    sp = asyncio.run(split_brief(TEXT, llm=ia_ok))
    assert sp is not None and len(sp.secciones) == 3
    assert asyncio.run(split_brief(TEXT, llm=ia_rota)) is None
    # Un brief de un solo material ni siquiera llama a la IA.
    async def no_debe_llamarse(_n):
        raise AssertionError("no tendría que llamar a la IA")
    assert asyncio.run(split_brief("Mesada 2 x 0,6 en Silestone Blanco Norte", llm=no_debe_llamarse)) is None
