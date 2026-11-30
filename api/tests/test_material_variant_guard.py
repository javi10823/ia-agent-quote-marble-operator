"""El brief pide Leather/Fiamatado y el pedido de cálculo trae la variante base: se fuerza."""
from app.modules.quote_engine.calculator import _find_material
from app.modules.quote_engine.material_variant_guard import (
    brief_variant_for_family,
    family_of,
    forced_material_variant,
)


def _forced(input_material, brief):
    return forced_material_variant(input_material, brief, _find_material)


def test_dux_7219_negro_brasil_leather_no_se_cotiza_como_extra():
    brief = ("Cliente RI-E1, Funes. Mesada de 2,00 x 0,60 en Granito Negro Brasil Leather con zócalo "
             "de 2,60 ml x 0,10. Con colocación, flete a Funes y pegado de pileta. Descuento 5%.")
    assert _forced("GRANITO NEGRO BRASIL EXTRA", brief) == "Granito Negro Brasil Leather"


def test_el_material_forzado_es_el_sku_leather_y_cuesta_mas_que_extra():
    from app.modules.quote_engine.calculator import calculate_quote
    forced = _forced("GRANITO NEGRO BRASIL EXTRA", "mesada en granito negro brasil leather")
    base = {"client_name": "T", "project": "X", "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6}],
            "localidad": "rosario", "plazo": "30", "colocacion": False}
    leather = calculate_quote({**base, "material": forced})
    extra = calculate_quote({**base, "material": "GRANITO NEGRO BRASIL EXTRA"})
    assert leather["material_name"] == "GRANITO NEGRO BRASIL LEATHER"
    assert leather["material_price_unit"] > extra["material_price_unit"]        # 304 vs 275 USD/m²


def test_gris_mara_fiamatado_cierra_el_xfail_historico_del_pr_413():
    assert _forced("Granito Gris Mara", "Material: Granito Gris Mara Fiamatado 20mm") == "Granito Gris Mara Fiamatado"


def test_otras_familias_con_leather_en_el_catalogo():
    assert _forced("GRANITO GRIS PERLA 2 ESP", "mesada de granito gris perla leather") == "Granito Gris Perla Leather"


def test_extra_antes_de_la_variante_tambien_cuenta():
    assert _forced("GRANITO NEGRO BRASIL EXTRA", "negro brasil extra leather 2 cm") == "Granito Negro Brasil Leather"


def test_si_el_pedido_ya_trae_la_variante_no_se_toca():
    assert _forced("GRANITO NEGRO BRASIL LEATHER", "negro brasil leather") is None


def test_brief_sin_variante_no_fuerza_nada():
    assert _forced("GRANITO NEGRO BRASIL EXTRA", "mesada de granito negro brasil, 2 x 0,60") is None


def test_dos_materiales_en_el_mismo_brief_es_ambiguo_y_no_fuerza():
    brief = "parrilla en granito negro brasil leather: 1,84 x 0,62. aparte, en granito negro brasil extra: 0,805 x 0,575"
    assert _forced("GRANITO NEGRO BRASIL EXTRA", brief) is None


def test_una_variante_que_el_catalogo_no_tiene_no_se_inventa():
    # "Negro Brasil Fiamatado" no existe: el buscador difuso lo mandaría a Negro Absoluto.
    assert _forced("GRANITO NEGRO BRASIL EXTRA", "mesada en granito negro brasil fiamatado") is None


def test_otro_material_no_se_ve_afectado():
    assert _forced("SILESTONE BLANCO NORTE", "silestone blanco norte, mesada de leather") is None
    assert _forced(None, "negro brasil leather") is None


def test_familia_y_variante_helpers():
    assert family_of("GRANITO NEGRO BRASIL EXTRA") == "negro brasil"
    assert family_of("GRANITO GRIS PERLA 2 ESP") == "gris perla"
    assert brief_variant_for_family("gris mara  fiamatado", "gris mara") == "fiamatado"
    assert brief_variant_for_family("el leather no tiene que ver con gris mara", "gris mara") is None
