"""La merma se decide por la FAMILIA del catálogo (material_type), no por el nombre.

Caso real: «PURASTINE CREMA PISA» y «PURA STONE BLANCO CANA» son Purastone (sintético) en el catálogo, pero
su nombre no contiene «purastone»: por nombre se trataban como piedra natural y no cobraban sobrante.
"""
import pytest

from app.modules.quote_engine.calculator import calculate_merma, calculate_quote

# Cualquier m² cuyo desperdicio de placa (4,20 m²) supere el umbral de 1 m²: 2,5 m² → sobra 1,7.
M2 = 2.5


@pytest.mark.parametrize("sku,catalogo", [("PURAPISA", "materials-purastone"), ("PURACANA", "materials-purastone")])
def test_nombres_del_catalogo_que_no_dicen_purastone_son_sinteticos(sku, catalogo):
    import json, os
    ruta = os.path.join(os.path.dirname(__file__), "..", "catalog", f"{catalogo}.json")
    item = next(i for i in json.load(open(ruta)) if i["sku"] == sku)
    assert "purastone" not in item["name"].lower()          # el nombre NO delata la familia
    m = calculate_merma(M2, item["name"], familia=item["material_type"])
    assert m["aplica"] is True and m["sobrante_m2"] == 0.85  # desperdicio 1,7 × 0,5


def test_el_calculo_completo_cobra_sobrante_en_purastine_crema_pisa():
    r = calculate_quote({
        "client_name": "C", "project": "P", "material": "PURASTINE CREMA PISA",
        "catalog": "materials-purastone", "sku": "PURAPISA",
        "pieces": [{"largo": 4.17, "prof": 0.60, "descripcion": "Mesada"}],
        "localidad": "Rosario", "colocacion": True, "pileta": "empotrada_cliente", "plazo": "30 dias",
    })
    assert r["ok"] is True
    assert r["merma"]["aplica"] is True


@pytest.mark.parametrize("nombre,familia", [
    ("GRANITO NEGRO BRASIL EXTRA", "granito"),
    ("GRANITO GRIS MARA", "granito"),
    ("MARMOL TRAVERTINO", "marmol"),
])
def test_naturales_siguen_sin_merma(nombre, familia):
    assert calculate_merma(M2, nombre, familia=familia)["aplica"] is False


def test_negro_brasil_nunca_merma_aunque_el_nombre_diga_otra_cosa():
    assert calculate_merma(M2, "GRANITO NEGRO BRASIL EXTRA", familia="granito")["aplica"] is False


def test_sin_familia_se_decide_por_nombre_como_antes():
    assert calculate_merma(M2, "SILESTONE BLANCO NORTE")["aplica"] is True
    assert calculate_merma(M2, "GRANITO GRIS MARA")["aplica"] is False
