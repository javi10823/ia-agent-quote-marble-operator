"""Pedido escrito de corrido (el de Javi del 18/12): cada ambiente con SU material, sin «A y B» de materiales.

«Mesada de cocina de 2 x 0,60 en granito negro boreal y isla en mismo material de 1 x 1 metros. y vanitory de
1 metro x 0,60 en marmol blanco» tiene que dar 2 presupuestos (Cocina + Isla en el granito, Baño en el mármol), cada uno
con su ambiente. Con el chip de arriba y los «\\r\\n» reales del navegador. Sin modelos: todo es el splitter puro."""
import pytest

from app.modules.quote_engine import brief_splitter as bs

CHIP = "Cliente: javier olivieri · Ambiente: cocina · Plazo: 3 semanas\r\n\r\n"
PRODUCCION = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal y isla en mismo material de 1 x 1 metros. "
                     "y vanitory de 1 metro x 0,60 en marmol blanco")


def _resumen(sp):
    return [(s.ambiente_clave, s.material) for s in sp.secciones]


def _chequear_dos_presupuestos(sp):
    assert sp is not None and len(sp.secciones) == 2
    assert [s.ambiente_clave for s in sp.secciones] == ["cocina", "bano"]
    assert sp.secciones[0].material == "Granito Negro Boreal"
    assert sp.secciones[1].material.lower().startswith("marmol blanco")
    cocina, bano = sp.section_text(0), sp.section_text(1)
    assert "isla" in cocina.lower() and "vanitory" not in cocina and "marmol" not in cocina
    assert "vanitory" in bano.lower() and "cocina" not in bano.split("\n\n", 1)[1] and "isla" not in bano
    assert cocina.startswith("Cliente: javier olivieri") and "\r" not in cocina
    # el material de la sección no arrastra la «y» del corte
    assert not any(s.material.lower().endswith((" y", " e")) for s in sp.secciones)


def test_el_brief_de_produccion_da_cocina_con_isla_y_bano():
    sp = bs.alternativas_por_linea(PRODUCCION)
    _chequear_dos_presupuestos(sp)
    assert [s.ambiente_etiqueta for s in sp.secciones] == ["Cocina", "Baño"]
    assert [s.ambiente_orden for s in sp.secciones] == [1, 2]
    assert sp.secciones[0].lineas == [2, 3]  # la isla viaja con la cocina


@pytest.mark.asyncio
async def test_split_brief_lo_resuelve_sin_la_ia():
    async def _sin_ia(_):
        raise AssertionError("no tenía que llamar a la IA")

    _chequear_dos_presupuestos(await bs.split_brief(PRODUCCION, llm=_sin_ia))


def test_separado_con_punto():
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal. Isla en mismo material de 1 x 1 metros. "
                "Vanitory de 1 metro x 0,60 en marmol blanco")
    _chequear_dos_presupuestos(bs.alternativas_por_linea(t))


def test_separado_con_comas_e_igual():
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal, isla de 1 x 1 igual, "
                "vanitory de 1 metro x 0,60 en marmol blanco")
    sp = bs.alternativas_por_linea(t)
    _chequear_dos_presupuestos(sp)
    assert "igual" in sp.section_text(0)  # la isla va al grupo de la cocina


def test_separado_con_punto_y_coma_y_lo_mismo():
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal; isla de 1 x 1 lo mismo; "
                "vanitory de 1 metro x 0,60 en marmol blanco")
    sp = bs.alternativas_por_linea(t)
    _chequear_dos_presupuestos(sp)
    assert "lo mismo" in sp.section_text(0)


def test_con_saltos_de_linea_y_mismo_material_que_la_cocina():
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal\r\n"
                "isla de 1 x 1 en mismo material que la cocina\r\n"
                "vanitory de 1 metro x 0,60 en marmol blanco")
    _chequear_dos_presupuestos(bs.alternativas_por_linea(t))


def test_la_herencia_va_a_la_cabecera_de_arriba_si_el_renglon_no_nombra_otra():
    # «igual» sin «que la cocina»: se une a la cabecera inmediatamente anterior, no a la del baño
    t = CHIP + ("vanitory de 1 metro x 0,60 en marmol blanco\r\n"
                "mesada de cocina de 2 x 0,60 en granito negro boreal\r\n"
                "isla de 1 x 1 igual")
    sp = bs.alternativas_por_linea(t)
    assert sp is not None and _resumen(sp)[0][0] == "bano" and _resumen(sp)[1][0] == "cocina"
    assert "isla" in sp.section_text(1) and "isla" not in sp.section_text(0)


def test_una_pieza_con_medidas_sin_material_ni_frase_de_herencia_no_se_adivina():
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal\r\n"
                "isla de 1 x 1\r\n"
                "vanitory de 1 metro x 0,60 en marmol blanco")
    assert bs.alternativas_por_linea(t) is None


def test_un_punto_decimal_no_corta_el_pedido():
    t = CHIP + "Mesada de cocina de 2.60 x 0.60 en granito negro boreal y vanitory de 1 x 0.60 en marmol blanco"
    assert [x for x in bs.number_lines(t) if x.strip()][1:] == [
        "Mesada de cocina de 2.60 x 0.60 en granito negro boreal", "vanitory de 1 x 0.60 en marmol blanco"]


def test_vanitory_con_dos_opciones_de_marmol_da_dos_presupuestos_bano_a_elegir():
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal\r\n"
                "vanitory de 1 x 0,60, dos opciones de marmol")
    sp = bs.alternativas_por_linea(t)
    assert sp is not None
    assert [(s.ambiente_clave, s.elegir_material, s.orden_material) for s in sp.secciones] == [
        ("cocina", False, 0), ("bano", True, 0), ("bano", True, 1)]


def test_vanitory_solo_con_dos_opciones_de_marmol():
    sp = bs.alternativas_por_linea(CHIP + "vanitory de 1 x 0,60, dos opciones de marmol")
    assert sp is not None and [(s.ambiente_clave, s.elegir_material) for s in sp.secciones] == [("bano", True)] * 2


@pytest.mark.asyncio
async def test_los_conectores_y_las_frases_salen_de_la_config(monkeypatch):
    """Sin «y» como conector el pedido de producción ya no se parte: la regla vive en la config, no en el código."""
    from app.modules.quote_engine import context_requirements as cr

    base = cr.contexto_por_ambiente_config()
    monkeypatch.setattr(cr, "contexto_por_ambiente_config", lambda: {**base, "conectores_ambiente": [","]})
    assert not any(l.startswith("isla") for l in bs.number_lines(PRODUCCION))  # sin «y» la isla ya no se corta sola
    monkeypatch.setattr(cr, "contexto_por_ambiente_config", lambda: {**base, "frases_mismo_material": []})
    t = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal, isla de 1 x 1 igual, "
                "vanitory de 1 metro x 0,60 en marmol blanco")
    assert bs.alternativas_por_linea(t) is None
