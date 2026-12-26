"""Los números que antes estaban escritos en el código ahora salen de la config:
con el valor de siempre el resultado es idéntico, y si se edita, el resultado cambia."""
import pytest

from app.core import company_config
from app.modules.quote_engine.calculator import calculate_merma, calculate_quote


def _con(monkeypatch, **cambios):
    """Config vigente con rutas puestas a mano: {'building.divisor_mano_de_obra': 1.0, ...}."""
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in company_config.get_config().items()}
    for ruta, valor in cambios.items():
        nodo = cfg
        *padres, hoja = ruta.split(".")
        for p in padres:
            nodo = nodo.setdefault(p, {})
        nodo[hoja] = valor
    monkeypatch.setattr(company_config, "_cache", cfg)
    monkeypatch.setattr(company_config, "_cache_ts", None)


def _piece(largo, prof=0.60, desc="Mesada"):
    return {"largo": largo, "prof": prof, "descripcion": desc}


def _quote(pieces, **extra):
    q = {
        "client_name": "Cliente Particular", "project": "Cocina test", "material": "Blanco Paloma",
        "catalog": "materials-purastone", "sku": "PALOMA", "pieces": pieces, "localidad": "Rosario",
        "colocacion": True, "pileta": "empotrada_cliente", "plazo": "30 dias",
    }
    q.update(extra)
    return q


# ── Valores de siempre ────────────────────────────────────────────────────────

def test_los_valores_de_siempre_estan_en_la_config():
    assert company_config.divisor_mano_de_obra_edificio() == 1.05
    assert company_config.fraccion_sobrante() == 0.5
    assert company_config.fraccion_pulido_extra() == 0.5
    assert company_config.regrueso_alto_m() == 0.05
    assert company_config.dos_tramos_desde_m() == 3.0
    assert company_config.rango_descuento_operador() == (1, 50)


@pytest.mark.parametrize("fn,ruta,malo", [
    (company_config.divisor_mano_de_obra_edificio, "building.divisor_mano_de_obra", 0),
    (company_config.divisor_mano_de_obra_edificio, "building.divisor_mano_de_obra", "abc"),
    (company_config.fraccion_sobrante, "merma.fraccion_sobrante", 2),
    (company_config.fraccion_pulido_extra, "flete.fraccion_pulido_extra", -1),
    (company_config.regrueso_alto_m, "measurements.regrueso_alto_m", 5),
    (company_config.dos_tramos_desde_m, "measurements.dos_tramos_desde_m", True),
])
def test_un_valor_invalido_cae_al_de_siempre(monkeypatch, fn, ruta, malo):
    defecto = fn()
    _con(monkeypatch, **{ruta: malo})
    assert fn() == defecto


def test_rango_de_descuento_invertido_cae_al_de_siempre(monkeypatch):
    _con(monkeypatch, **{"discount.operador_min_pct": 40, "discount.operador_max_pct": 10})
    assert company_config.rango_descuento_operador() == (1, 50)


# ── Cada número cambia el resultado ───────────────────────────────────────────

def test_fraccion_sobrante(monkeypatch):
    base = calculate_merma(3.0, "silestone")          # desperdicio ≥ umbral
    assert base["aplica"] and base["sobrante_m2"] == round(base["desperdicio"] * 0.5, 2)
    _con(monkeypatch, **{"merma.fraccion_sobrante": 1.0})
    assert calculate_merma(3.0, "silestone")["sobrante_m2"] == base["desperdicio"]
    _con(monkeypatch, **{"merma.fraccion_sobrante": 0})
    assert calculate_merma(3.0, "silestone")["sobrante_m2"] == 0


def _mo(result, texto):
    return [m for m in result["mo_items"] if texto in m["description"].lower()]


def test_divisor_de_edificio(monkeypatch):
    q = _quote([_piece(4.0, 2.5), _piece(4.0, 2.5)], is_edificio=True, colocacion=False)
    base = calculate_quote(q)
    assert base.get("ok") is True
    item = next(m for m in base["mo_items"] if m.get("edificio_discount"))
    _con(monkeypatch, **{"building.divisor_mano_de_obra": 1.0})
    sin = calculate_quote(q)
    item2 = next(m for m in sin["mo_items"] if m["description"] == item["description"])
    assert abs(item2["unit_price"] - item["unit_price"] * 1.05) <= 1   # sin divisor = el precio con IVA entero


def test_pulido_extra_del_flete(monkeypatch):
    q = _quote([_piece(2.0, 0.6)], localidad="Pérez")
    base = calculate_quote(q)
    p = _mo(base, "pulido de cantos")
    assert p, "Pérez con colocación debe llevar pulido extra"
    flete = _mo(base, "flete")[0]
    assert p[0]["unit_price"] == round(flete["unit_price"] * 0.5)
    _con(monkeypatch, **{"flete.fraccion_pulido_extra": 1.0})
    p2 = _mo(calculate_quote(q), "pulido de cantos")[0]
    assert p2["unit_price"] == flete["unit_price"]


def test_regrueso_alto(monkeypatch):
    q = _quote([_piece(2.0, 0.6)], regrueso=True, regrueso_ml=10.0)
    base = calculate_quote(q)
    _con(monkeypatch, **{"measurements.regrueso_alto_m": 0.10})
    mas = calculate_quote(q)
    assert round(mas["material_m2"] - base["material_m2"], 2) == 0.5   # 10 ml × (0.10 − 0.05)


def test_dos_tramos(monkeypatch):
    q = _quote([_piece(3.2, 0.6)])
    assert "2 TRAMOS" in str(calculate_quote(q))
    _con(monkeypatch, **{"measurements.dos_tramos_desde_m": 4.0})
    assert "2 TRAMOS" not in str(calculate_quote(q))


def test_rango_de_descuento_del_operador(monkeypatch):
    from app.modules.agent.discount_authority import authorize_discounts

    def decidir():
        return authorize_discounts(60, None, "poné descuento 60%", "poné descuento 60%")

    assert 60 in [r[1] for r in decidir().rejected]          # fuera de 1–50
    _con(monkeypatch, **{"discount.operador_max_pct": 70})
    assert decidir().discount_pct == 60


# ── Mínimo de colocación y flete de edificio: el validador no discute con la config ──

def test_el_validador_de_colocacion_sigue_al_minimo_de_la_config(monkeypatch):
    from app.modules.agent.tools.validation_tool import _check_colocacion_qty

    qdata = {"colocacion": True, "material_m2": 0.5, "mo_items": [{"description": "Colocación", "quantity": 2.0}]}
    _con(monkeypatch, **{"colocacion.min_quantity": 2.0})
    assert _check_colocacion_qty(qdata)[1] == []          # esperado max(0.5, 2) = 2 → coincide
    _con(monkeypatch, **{"colocacion.min_quantity": 1.0})
    assert _check_colocacion_qty(qdata)[1] != []          # esperado 1 → avisa


def test_colocacion_minima_cambia_el_calculo(monkeypatch):
    q = _quote([_piece(1.0, 0.5)])                        # 0,5 m²
    base = next(m for m in calculate_quote(q)["mo_items"] if "colocaci" in m["description"].lower())
    assert base["quantity"] == 1.0
    _con(monkeypatch, **{"colocacion.min_quantity": 3.0})
    mas = next(m for m in calculate_quote(q)["mo_items"] if "colocaci" in m["description"].lower())
    assert mas["quantity"] == 3.0


# ── Listas de materiales y placas: se leen en cada uso ───────────────────────

def test_las_listas_de_materiales_siguen_a_la_config(monkeypatch):
    from app.modules.quote_engine import calculator as calc

    assert "silestone" in calc.sinteticos() and "granito" not in calc.sinteticos()
    assert "silestone" in calc.SINTETICOS            # nombre viejo (PEP 562) sigue andando
    _con(monkeypatch, **{"materials.sinteticos": ["silestone", "granito"]})
    assert "granito" in calc.sinteticos() and "granito" in calc.SINTETICOS
    # y el cálculo de merma lo respeta: un granito pasa a llevar merma
    assert calc.calculate_merma(3.0, "granito")["aplica"] is True


def test_el_tamano_de_placa_cambia_la_merma(monkeypatch):
    from app.modules.quote_engine.calculator import calculate_merma

    base = calculate_merma(8.0, "dekton")
    _con(monkeypatch, **{"plate_sizes": {"estandar": {"m2": 4.2}, "especial": {"m2": 10.0}}})
    assert calculate_merma(8.0, "dekton")["desperdicio"] != base["desperdicio"]


def test_un_nombre_desconocido_del_modulo_sigue_siendo_error():
    from app.modules.quote_engine import calculator as calc

    with pytest.raises(AttributeError):
        calc.NO_EXISTE
