"""Hallazgos E3 y E5 del barrido adversarial (11/12/2026)."""
from app.modules.quote_engine.pileta_tipo import mezcla_piletas
from app.modules.quote_engine.text_parser import descontar_patas_del_faldon


def test_cocina_johnson_mas_lavadero_de_apoyo_es_una_mezcla():
    t = "cocina mesada 3,00 x 0,62 pileta johnson doble, anafe\nlavadero 1,30 x 0,60 pileta de apoyo"
    assert mezcla_piletas(t) == {"apoyo": 1, "empotradas": 1}


def test_cantidades_de_apoyo_con_x():
    t = "pileta empotrada en cocina. baño principal vanitory 1,40 x 0,52 x2 bachas de apoyo. baño visitas bacha apoyo"
    assert mezcla_piletas(t) == {"apoyo": 3, "empotradas": 1}


def test_sin_mezcla_devuelve_none():
    assert mezcla_piletas("mesada 1,20 con pileta de apoyo") is None
    assert mezcla_piletas("pileta empotrada johnson simple, anafe") is None
    assert mezcla_piletas("") is None


def _isla(*faldones):
    return [
        {"description": "Tapa isla", "largo": 2.2, "prof": 1.0, "quantity": 1},
        {"description": "Pata de isla", "largo": 1.0, "prof": 0.9, "quantity": 2},
        *faldones,
    ]


def _ml(piezas):
    return round(sum(p["largo"] * p.get("quantity", 1) for p in piezas if p.get("tipo") == "faldon"), 2)


def test_faldon_perimetral_en_un_solo_renglon_no_cuenta_los_lados_de_las_patas():
    piezas = _isla({"description": "Faldón perimetral", "largo": 6.4, "alto": 0.10, "tipo": "faldon", "quantity": 1})
    assert _ml(descontar_patas_del_faldon(piezas)) == 4.4


def test_faldon_perimetral_mal_repartido_por_el_modelo_se_rearma():
    # salida real del modelo: frente 2,2 + los dos lados de 1,0 (justo donde van las patas)
    piezas = _isla(
        {"description": "Faldón perimetral", "largo": 2.2, "alto": 0.1, "tipo": "faldon", "quantity": 1},
        {"description": "Faldón perimetral", "largo": 1.0, "alto": 0.1, "tipo": "faldon", "quantity": 2},
    )
    out = descontar_patas_del_faldon(piezas)
    assert _ml(out) == 4.4 and [p["largo"] for p in out if p.get("tipo") == "faldon"] == [2.2]
    assert next(p for p in out if p.get("tipo") == "faldon")["quantity"] == 2
    assert piezas[2]["largo"] == 2.2  # no muta la entrada


def test_faldon_que_no_es_perimetral_o_sin_patas_queda_igual():
    base = [{"description": "Isla", "largo": 2.2, "prof": 1.0, "quantity": 1},
            {"description": "Faldón perimetral", "largo": 6.4, "alto": 0.05, "tipo": "faldon", "quantity": 1}]
    assert descontar_patas_del_faldon(base) == base  # sin patas
    con_pata = _isla({"description": "Faldón frente", "largo": 2.2, "alto": 0.05, "tipo": "faldon", "quantity": 1})
    assert _ml(descontar_patas_del_faldon(con_pata)) == 2.2
