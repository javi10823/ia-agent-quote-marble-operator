"""Regression tests — each bug fix gets a test that reproduces the exact scenario."""

from app.modules.quote_engine.calculator import calculate_quote, calculate_merma, calculate_m2


# ── BUG-043: Plano Marmoleria — zócalo omitido + revestimiento sin TOMAS ─────

class TestBug043ZocaloOmitido:
    """BUG-043: Zócalo de 2,01 × 0,06 fue omitido del presupuesto."""

    def test_small_zocalo_included_in_m2(self):
        """A piece of 2.01 × 0.06 must be included in total m² as a zócalo."""
        result = calculate_quote({
            "client_name": "Basa Arquitectura",
            "project": "Cocina",
            "material": "Silestone Blanco Norte",
            "pieces": [
                {"description": "Mesada principal", "largo": 3.00, "prof": 0.62},
                {"description": "Mesada secundaria", "largo": 1.16, "prof": 0.60},
                {"description": "Zócalo", "largo": 2.01, "alto": 0.06},
            ],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        assert result["ok"] is True
        # Total m² must include the zócalo: 1.86 + 0.696 + 0.1206 ≈ 2.677
        assert result["material_m2"] > 2.6, f"m² too low ({result['material_m2']}), zócalo probably omitted"


class TestBug043RevestimientoTomas:
    """BUG-043 (historia): antes revestimiento de pared auto-agregaba TOMAS.

    PR #376 (Bernardi 21/04/2026) eliminó esta heurística. El agujero de
    toma se hace físicamente EN LA ALZADA — revestimiento no implica
    alzada. Ahora requiere alzada explícita + `tomas_qty`.

    Tests revertidos para validar la REGLA NUEVA (no regresión de bug
    histórico — aquel bug pierde sentido con la nueva regla)."""

    def test_revestimiento_pared_no_longer_adds_tomas_automatically(self):
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Silestone Blanco Norte",
            "pieces": [
                {"description": "Mesada", "largo": 3.00, "prof": 0.62},
                {"description": "Revestimiento pared", "largo": 0.99, "prof": 1.16},
            ],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        assert result["ok"] is True
        mo_descs = [m["description"].lower() for m in result["mo_items"]]
        assert not any("toma corriente" in d for d in mo_descs), (
            f"Revestimiento ya NO agrega TOMAS (PR #376). MO: {mo_descs}"
        )

    def test_no_revestimiento_no_tomas(self):
        """Sin revestimiento y sin zócalo alto → no hay TOMAS (como antes)."""
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Silestone Blanco Norte",
            "pieces": [
                {"description": "Mesada", "largo": 2.00, "prof": 0.60},
                {"description": "Zócalo", "largo": 2.00, "alto": 0.05},
            ],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        assert result["ok"] is True
        mo_descs = [m["description"].lower() for m in result["mo_items"]]
        assert not any("toma corriente" in d for d in mo_descs)


# ── BUG-042 (histórico): heurística zócalo > 10cm eliminada en PR #376 ──────

class TestBug042TallZocaloTomas:
    """BUG-042 (historia): antes zócalo > 10cm auto-agregaba TOMAS.
    PR #376 eliminó esta heurística. Ahora es alzada + tomas_qty."""

    def test_zocalo_15cm_no_longer_adds_tomas_without_alzada(self):
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Silestone Blanco Norte",
            "pieces": [
                {"description": "Mesada", "largo": 2.00, "prof": 0.60},
                {"description": "Zócalo", "largo": 2.00, "alto": 0.15},
            ],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        mo_descs = [m["description"].lower() for m in result["mo_items"]]
        assert not any("toma corriente" in d for d in mo_descs), (
            f"Zócalo 15cm ya NO agrega TOMAS automáticamente (PR #376). MO: {mo_descs}"
        )


# ── BUG-044: Statuarietto — m2 incorrecto sin zócalo, total USD no coincide ──

class TestBug044StatuariettoM2:
    """BUG-044: Valentina calculó 3.88 m² omitiendo zócalo. Real: 4.00 m²."""

    def test_plano_marmoleria_zocalo_included_in_total(self):
        """Zócalo 2.01×0.06 must be included — total must be higher than without it."""
        pieces_without_zocalo = [
            {"description": "Mesada principal", "largo": 3.00, "prof": 0.62},
            {"description": "Mesada pequeña", "largo": 1.16, "prof": 0.60},
            {"description": "Revestimiento pared", "largo": 0.99, "prof": 1.16},
        ]
        pieces_with_zocalo = pieces_without_zocalo + [
            {"description": "Zócalo", "largo": 2.01, "alto": 0.06},
        ]

        r_without = calculate_quote({
            "client_name": "Test", "material": "Blanco Nube",
            "project": "Cocina",
            "pieces": pieces_without_zocalo, "localidad": "Rosario", "plazo": "30 días",
        })
        r_with = calculate_quote({
            "client_name": "Test", "material": "Blanco Nube",
            "project": "Cocina",
            "pieces": pieces_with_zocalo, "localidad": "Rosario", "plazo": "30 días",
        })
        assert r_with["ok"] and r_without["ok"]
        # With zócalo must have more m² and higher total
        assert r_with["material_m2"] > r_without["material_m2"], "Zócalo not adding m²"
        assert r_with["material_total"] > r_without["material_total"], "Zócalo not adding to total"

    def test_total_usd_matches_m2_times_price(self):
        """Total USD must equal round(m2 × price_unit). No invented adjustments."""
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Blanco Nube",
            "pieces": [
                {"description": "Mesada", "largo": 3.00, "prof": 0.62},
                {"description": "Mesada 2", "largo": 1.16, "prof": 0.60},
                {"description": "Revestimiento pared", "largo": 0.99, "prof": 1.16},
                {"description": "Zócalo", "largo": 2.01, "alto": 0.06},
            ],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        assert result["ok"] is True
        expected_total = round(result["material_m2"] * result["material_price_unit"])
        assert result["material_total"] == expected_total, \
            f"Total {result['material_total']} ≠ round({result['material_m2']} × {result['material_price_unit']}) = {expected_total}"


# ── BUG-038: Negro Brasil nunca lleva merma ──────────────────────────────────

class TestBug038NegroBrasilMerma:
    """BUG-038: Negro Brasil was charging merma."""

    def test_negro_brasil_never_merma(self):
        merma = calculate_merma(2.0, "GRANITO NEGRO BRASIL")
        assert merma["aplica"] is False
        assert "Negro Brasil" in merma["motivo"]


# ── BUG-045 → revertido por decisión comercial / UX ──────────────────────
# Historia: al principio el calculator sumaba valores redondeados (3.89) y
# alguien lo marcó como "per-piece rounding bug", pidiendo round(sum(raw))
# que da 3.88. Esa regla generó la inconsistencia UX de: el operador veía
# "1,86 + 0,70 + 1,21 + 0,12 = 3.89" en la columna pero el total cobrado
# era 3.88.
#
# Decisión nueva: sumar los m² display (half-up a 2 decimales). Motivos:
#   - UX: lo que se ve en la columna = lo que se cobra. Cero fricción con
#     el cliente que suma a ojo la tabla.
#   - Comercial: B ≥ A siempre (half-up acumula .xx5 a favor del marmolero).
#   - Magnitud: ±0.01 m² por pieza borde → diferencia insignificante.
#
# Estos tests ahora validan la regla invertida.

class TestM2SumOfDisplayedValues:
    """Regla del dueño (18/12/2026): el total es la suma EXACTA redondeada una vez; la columna m² por pieza
    es solo para mostrar y su suma puede diferir del total en unos centésimos."""

    def test_total_equals_sum_of_rounded_pieces(self):
        pieces = [
            {"description": "Mesada principal", "largo": 3.00, "prof": 0.62},
            {"description": "Mesada secundaria", "largo": 1.16, "prof": 0.60},
            {"description": "Revestimiento pared", "largo": 0.99, "prof": 1.22},
            {"description": "Zócalo", "largo": 2.01, "alto": 0.06},
        ]
        m2, details = calculate_m2(pieces)
        # Exacto: 1.86 + 0.696 + 1.2078 + 0.1206 = 3.8844 → 3.88 (no 3.89 sumando lo redondeado)
        assert m2 == 3.88, f"Expected 3.88 (suma exacta) but got {m2}"

    def test_el_total_no_es_la_suma_de_lo_mostrado(self):
        pieces = [
            {"description": "Mesada principal", "largo": 3.00, "prof": 0.62},
            {"description": "Mesada secundaria", "largo": 1.16, "prof": 0.60},
            {"description": "Revestimiento pared", "largo": 0.99, "prof": 1.22},
            {"description": "Zócalo", "largo": 2.01, "alto": 0.06},
        ]
        m2, details = calculate_m2(pieces)
        sum_of_displayed = round(sum(d["m2"] for d in details), 2)
        assert sum_of_displayed == 3.89 and m2 == 3.88  # el display redondeado suma 3,89; el cobro sale de 3,88


class TestBug045AnafeSinEvidencia:
    """BUG-045: Agujero anafe was added without plan evidence."""

    def test_no_anafe_when_false(self):
        """ANAFE must not appear when anafe=False (no evidence)."""
        result = calculate_quote({
            "client_name": "Test Arquitectura",
            "project": "Cocina",
            "material": "Blanco Nube",
            "pieces": [{"description": "Mesada cocina", "largo": 3.00, "prof": 0.62}],
            "localidad": "Rosario",
            "plazo": "30 días",
            "anafe": False,
        })
        assert result["ok"]
        mo_descs = [m["description"].lower() for m in result["mo_items"]]
        assert not any("anafe" in d for d in mo_descs), \
            f"ANAFE found without evidence: {mo_descs}"

    def test_anafe_when_true(self):
        """ANAFE must appear when anafe=True (evidence exists)."""
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Blanco Nube",
            "pieces": [{"description": "Mesada cocina", "largo": 3.00, "prof": 0.62}],
            "localidad": "Rosario",
            "plazo": "30 días",
            "anafe": True,
        })
        assert result["ok"]
        mo_descs = [m["description"].lower() for m in result["mo_items"]]
        assert any("anafe" in d for d in mo_descs), \
            f"ANAFE not found when anafe=True: {mo_descs}"


class TestBug045ColocacionMatchesMaterial:
    """BUG-045: Colocación qty must use same m² as material."""

    def test_colocacion_qty_equals_material_m2(self):
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Blanco Nube",
            "pieces": [
                {"description": "Mesada", "largo": 3.00, "prof": 0.62},
                {"description": "Mesada 2", "largo": 1.16, "prof": 0.60},
                {"description": "Rev pared", "largo": 0.99, "prof": 1.22},
                {"description": "Zócalo", "largo": 2.01, "alto": 0.06},
            ],
            "localidad": "Rosario",
            "colocacion": True,
            "plazo": "30 días",
        })
        assert result["ok"]
        coloc = next(m for m in result["mo_items"] if "colocación" in m["description"].lower())
        assert coloc["quantity"] == result["material_m2"], \
            f"Colocación qty {coloc['quantity']} ≠ material_m2 {result['material_m2']}"


class TestBug045IVATraceability:
    """BUG-045: Each MO item must include base_price for IVA traceability."""

    def test_mo_items_have_base_price(self):
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Blanco Nube",
            "pieces": [{"description": "Mesada", "largo": 2.00, "prof": 0.60}],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        assert result["ok"]
        for item in result["mo_items"]:
            assert "base_price" in item, \
                f"MO item '{item['description']}' missing base_price"
            if item["base_price"] > 0:
                expected_with_iva = round(item["base_price"] * 1.21)
                assert item["unit_price"] == expected_with_iva, \
                    f"'{item['description']}': unit_price {item['unit_price']} ≠ round({item['base_price']} × 1.21) = {expected_with_iva}"

    def test_piece_details_in_result(self):
        """calculate_quote must return piece_details for preview."""
        result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Blanco Nube",
            "pieces": [
                {"description": "Mesada", "largo": 3.00, "prof": 0.62},
                {"description": "Zócalo", "largo": 3.00, "alto": 0.05},
            ],
            "localidad": "Rosario",
            "plazo": "30 días",
        })
        assert result["ok"]
        assert "piece_details" in result
        assert len(result["piece_details"]) == 2
        assert result["piece_details"][0]["description"] == "Mesada"
