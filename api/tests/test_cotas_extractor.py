"""Tests for cotas_extractor — deterministic dimension extraction from plans."""
import os
import pytest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-test-fake")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("APP_ENV", "test")

from app.modules.quote_engine.cotas_extractor import (
    Cota,
    extract_cotas_from_drawing,
    format_cotas_for_prompt,
    _normalize_value,
    _rejoin_adjacent_numeric_tokens,
    _apply_mm_heuristic,
)

FIXTURES = Path(__file__).parent / "fixtures"
MUNGE_PDF = FIXTURES / "munge_planilla.pdf"


# ═══════════════════════════════════════════════════════
# Unit tests — pure functions
# ═══════════════════════════════════════════════════════

class TestNormalizeValue:
    def test_decimal_point(self):
        assert _normalize_value("1.72") == 1.72

    def test_decimal_comma_to_float(self):
        """'2,50' must normalize to float 2.5, not string equality."""
        result = _normalize_value("2,50")
        assert result == 2.5
        assert isinstance(result, float)

    def test_integer_rejected(self):
        """Plain integers are NOT cotas (could be codes, scales)."""
        assert _normalize_value("600") is None
        assert _normalize_value("02") is None

    def test_invalid_string(self):
        assert _normalize_value("abc") is None
        assert _normalize_value("") is None

    def test_ratio_rejected(self):
        """'1:50' is not a decimal cota."""
        assert _normalize_value("1:50") is None


class TestRejoinAdjacent:
    def test_joins_split_numeric(self):
        """['1', '.74'] adjacent on same line should join to '1.74'."""
        words = [
            {"text": "1", "x0": 100, "x1": 105, "top": 200, "bottom": 210},
            {"text": ".74", "x0": 106, "x1": 115, "top": 200, "bottom": 210},
        ]
        joined = _rejoin_adjacent_numeric_tokens(words)
        assert len(joined) == 1
        assert joined[0]["text"] == "1.74"

    def test_does_not_join_different_lines(self):
        """Tokens on different lines should NOT be merged."""
        words = [
            {"text": "1", "x0": 100, "x1": 105, "top": 200, "bottom": 210},
            {"text": ".74", "x0": 106, "x1": 115, "top": 400, "bottom": 410},
        ]
        joined = _rejoin_adjacent_numeric_tokens(words)
        assert len(joined) == 2

    def test_does_not_join_if_invalid_number(self):
        """If the concatenation isn't a valid cota, don't merge."""
        words = [
            {"text": "MESADA", "x0": 100, "x1": 150, "top": 200, "bottom": 210},
            {"text": "COCINA", "x0": 151, "x1": 210, "top": 200, "bottom": 210},
        ]
        joined = _rejoin_adjacent_numeric_tokens(words)
        assert len(joined) == 2


class TestMmHeuristic:
    def test_does_not_convert_small_values(self):
        values = [0.60, 1.72, 0.75, 1.55, 1.74]
        converted, was_mm = _apply_mm_heuristic(values)
        assert was_mm is False
        assert converted == values

    def test_converts_when_80pct_are_big(self):
        """5 of 5 values > 100 → all converted."""
        values = [600.0, 1720.0, 750.0, 1550.0, 1740.0]
        converted, was_mm = _apply_mm_heuristic(values)
        assert was_mm is True
        assert converted[0] == 0.6
        assert converted[1] == 1.72

    def test_mixed_under_threshold_not_converted(self):
        """3 of 5 values > 100 (60%) — below 80% → no conversion."""
        values = [600.0, 1720.0, 750.0, 1.55, 1.74]
        converted, was_mm = _apply_mm_heuristic(values)
        assert was_mm is False
        assert converted == values

    def test_empty_list(self):
        converted, was_mm = _apply_mm_heuristic([])
        assert was_mm is False
        assert converted == []


# ═══════════════════════════════════════════════════════
# Integration test — real Munge PDF
# ═══════════════════════════════════════════════════════

class TestMungeRealPDF:
    """Tests with the real Munge planilla PDF from tests/fixtures/."""

    @pytest.mark.skipif(
        not MUNGE_PDF.exists(),
        reason=f"Munge fixture not found at {MUNGE_PDF}"
    )
    def test_extracts_all_five_cotas(self):
        """Extract exactly [0.60, 1.55, 1.72, 0.75, 1.74] from Munge plan.

        These are the 5 cotas visible in the drawing:
          - 0.60 m (ancho del tramo con pileta)
          - 1.55 m (largo del tramo con pileta, rotada)
          - 1.72 m (largo del tramo principal)
          - 0.75 m (ancho del tramo principal, rotada)
          - 1.74 m (largo del zócalo de fondo)
        """
        import pdfplumber
        from app.modules.quote_engine.planilla_parser import detect_table_x_from_words

        with pdfplumber.open(MUNGE_PDF) as pdf:
            page = pdf.pages[0]
            table_x0 = detect_table_x_from_words(page)
            assert table_x0 > 0, "Could not detect table x0 in Munge plan"

            cotas = extract_cotas_from_drawing(page, table_x0, dpi=300)

        values = sorted([c.value for c in cotas])
        expected = sorted([0.60, 1.55, 1.72, 0.75, 1.74])
        assert values == pytest.approx(expected, abs=0.01), (
            f"Expected cotas {expected}, got {values}"
        )

    @pytest.mark.skipif(
        not MUNGE_PDF.exists(),
        reason="Munge fixture not found"
    )
    def test_coordinates_in_crop_space(self):
        """Coordinates must be in pixels at the given DPI, not PDF points."""
        import pdfplumber
        from app.modules.quote_engine.planilla_parser import detect_table_x_from_words

        with pdfplumber.open(MUNGE_PDF) as pdf:
            page = pdf.pages[0]
            table_x0 = detect_table_x_from_words(page)
            cotas = extract_cotas_from_drawing(page, table_x0, dpi=300)

        # Page width is 1191 pt, so at 300 DPI the crop is ~4960 pixels wide.
        # Table starts at ~713 pt = ~2970 pixels — cotas must all be < 2970.
        table_x_px = table_x0 * (300 / 72)
        for c in cotas:
            assert c.x < table_x_px, (
                f"Cota {c.text} at x={c.x} px should be < table_x_px={table_x_px:.0f}"
            )
            # All cotas should have positive width/height (valid bbox)
            assert c.width > 0 and c.height > 0, f"Invalid bbox for {c.text}"

    @pytest.mark.skipif(
        not MUNGE_PDF.exists(),
        reason="Munge fixture not found"
    )
    def test_scale_factor_correct(self):
        """With DPI=300, scale is 300/72=4.17. A cota at PDF x0=100pt
        should be at crop_x ≈ 417 px."""
        import pdfplumber
        from app.modules.quote_engine.planilla_parser import detect_table_x_from_words

        with pdfplumber.open(MUNGE_PDF) as pdf:
            page = pdf.pages[0]
            table_x0 = detect_table_x_from_words(page)
            # Get raw PDF x of the 1.74 cota (we know it's at ~x0=373 pt)
            raw_words = page.extract_words(use_text_flow=True)
            cota_1_74 = next((w for w in raw_words if w['text'] == '1.74'), None)
            assert cota_1_74 is not None, "1.74 word not found in Munge PDF"
            pdf_x = cota_1_74['x0']

            cotas = extract_cotas_from_drawing(page, table_x0, dpi=300)
            cota = next((c for c in cotas if c.text == '1.74'), None)
            assert cota is not None
            expected_crop_x = pdf_x * (300 / 72)
            assert abs(cota.x - expected_crop_x) < 1.0, (
                f"Expected crop x ≈ {expected_crop_x:.1f}, got {cota.x}"
            )


# ═══════════════════════════════════════════════════════
# Fallback + prompt formatting
# ═══════════════════════════════════════════════════════

class TestFallbackAndFormatting:
    def test_empty_page_returns_empty_list(self):
        """Page with no text (scanned) → empty list, no crash."""

        class FakePage:
            width = 1000
            height = 800
            chars = []

            def extract_words(self, **kwargs):
                return []

        result = extract_cotas_from_drawing(FakePage(), table_x0=700, dpi=300)
        assert result == []

    def test_format_empty_cotas(self):
        assert format_cotas_for_prompt([]) == ""

    def test_format_includes_coordinates_and_values(self):
        cotas = [
            Cota(text="1.72", value=1.72, x=100.0, y=200.0, width=20, height=10),
            Cota(text="0.60", value=0.60, x=300.0, y=50.0, width=20, height=10),
        ]
        out = format_cotas_for_prompt(cotas)
        assert "1.72" in out
        assert "0.60" in out
        assert "COTAS DETECTADAS" in out
        assert "píxeles" in out  # coordinate note

    def test_format_marks_rotated(self):
        cotas = [
            Cota(text="0.75", value=0.75, x=100, y=200, width=10, height=20, rotated=True),
        ]
        out = format_cotas_for_prompt(cotas)
        assert "rotada" in out

    def test_format_marks_prefix(self):
        cotas = [
            Cota(text="Z0.07", value=0.07, x=100, y=200, width=20, height=10, prefix="Z"),
        ]
        out = format_cotas_for_prompt(cotas)
        assert "prefix=Z" in out


class _FakePage:
    height = 1000
    width = 1000

    def __init__(self, words):
        self._w = words

    def extract_words(self, use_text_flow=True):
        return [dict(w) for w in self._w]

    @property
    def chars(self):
        return []


def _w(text, x0, top):
    return {"text": text, "x0": x0, "x1": x0 + 6 * len(text), "top": top, "bottom": top + 10}


class TestCotaEnteraEnMetros:
    """Caso Mesada de Marina: el largo total estaba escrito "1" (=1,00 m) y se perdía."""

    BASE = [_w("0,92", 200, 300), _w("0,40", 100, 400), _w("0,65", 400, 300), _w("0,60", 300, 200)]

    def test_entero_suelto_se_toma_como_metros(self):
        page = _FakePage(self.BASE + [_w("1", 250, 500)])
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert 1.0 in valores

    def test_entero_dentro_de_una_frase_no_es_cota(self):
        frase = [_w("espesor:", 100, 600), _w("2", 160, 600), _w("cm", 170, 600)]
        page = _FakePage(self.BASE + frase)
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert 2.0 not in valores

    def test_con_pocas_cotas_decimales_no_se_toman_enteros(self):
        page = _FakePage([_w("0,92", 200, 300), _w("1", 250, 500)])
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert 1.0 not in valores


class TestSuperficieNoEsLargo:
    """COT 01: "1,53 m2" se leyó como un largo de 153 cm."""

    BASE = [_w("0,60", 300, 200), _w("0,64", 200, 300), _w("0,42", 100, 400), _w("1,36", 400, 400)]

    def test_numero_con_m2_al_lado_se_excluye(self):
        page = _FakePage(self.BASE + [_w("1,53", 500, 500), _w("m2", 530, 500)])
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert 1.53 not in valores and 1.36 in valores

    def test_mismo_numero_sin_m2_si_es_cota(self):
        page = _FakePage(self.BASE + [_w("0,59", 500, 500), _w("m2", 530, 500), _w("0,59", 150, 600)])
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert valores.count(0.59) == 1

    def test_superindice_m_cuadrado(self):
        page = _FakePage(self.BASE + [_w("2,12", 500, 500), _w("m²", 530, 500)])
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert 2.12 not in valores


class _PageConChars(_FakePage):
    def __init__(self, chars):
        super().__init__([])
        self._chars = chars

    @property
    def chars(self):
        return self._chars


def _vertical(texto, x0, top_inicial, paso=5.0):
    """Texto girado: los caracteres bajan en 'top' a medida que se leen hacia arriba."""
    out = []
    t = top_inicial
    for ch in texto:
        out.append({"text": ch, "x0": x0, "x1": x0 + 6, "top": t, "bottom": t + 4.5, "upright": False})
        t -= paso
    return out


class TestCotasVerticalesEnLaMismaColumna:
    """COT 01: tres cotas giradas (0,59 / 0,98 / 0,60) en la misma columna se pegaban en un solo texto."""

    def test_se_separan_por_el_hueco_vertical(self):
        chars = _vertical("0,59", 404, 250) + _vertical("0,98", 404, 450) + _vertical("0,60", 404, 340)
        horiz = [_w("0,60", 300, 200), _w("0,64", 200, 300), _w("0,42", 100, 400)]
        page = _PageConChars(chars)
        page._w = horiz
        valores = sorted(c.value for c in extract_cotas_from_drawing(page, table_x0=900))
        assert 0.59 in valores and 0.98 in valores and valores.count(0.6) == 2


class TestPlanoEnCentimetros:
    """Caso Mastrodicasa: la mesada acotada en cm (120, 45, 58…) y los únicos decimales eran
    el rótulo de una ventana (2,20 / 1,80 / 0,60), que el lector tomaba como mesada."""

    CM = [_w("120", 100, 300), _w("45", 300, 300), _w("58", 500, 300), _w("35", 100, 500),
          _w("50", 300, 500), _w("90", 500, 500)]

    def test_enteros_en_cm_pasan_a_metros_y_se_descartan_los_rotulos_decimales(self):
        page = _FakePage(self.CM + [_w("2.20", 700, 300), _w("0.60", 700, 500)])
        valores = sorted(c.value for c in extract_cotas_from_drawing(page, table_x0=900))
        assert valores == [0.35, 0.45, 0.5, 0.58, 0.9, 1.2]

    def test_plano_en_metros_con_algunos_enteros_no_cambia(self):
        page = _FakePage([_w("0,92", 200, 300), _w("0,40", 100, 400), _w("0,65", 400, 300),
                          _w("15", 600, 600), _w("80", 600, 700)])
        valores = sorted(c.value for c in extract_cotas_from_drawing(page, table_x0=900))
        assert valores == [0.4, 0.65, 0.92]

    def test_pocos_enteros_no_alcanzan_para_decidir_cm(self):
        # Con menos de 4 enteros no se decide cm (antes el mínimo era 6; ver planos sintéticos v03/v13/v18).
        page = _FakePage(self.CM[:3])
        assert extract_cotas_from_drawing(page, table_x0=900) == []


class TestTextoGiradoEnSentidoHorario:
    """En sentido horario (matriz b < 0) el texto se lee de arriba hacia abajo: «4» arriba y
    «5» abajo es 45, no 54."""

    def _horario(self, texto, x0, top):
        return [{"text": ch, "x0": x0, "x1": x0 + 6, "top": top + i * 5.0, "bottom": top + i * 5.0 + 4.5,
                 "upright": False, "matrix": (0.0, -0.12, 0.12, 0.0, 0, 0)} for i, ch in enumerate(texto)]

    def test_se_lee_de_arriba_hacia_abajo(self):
        page = _PageConChars(self._horario("0,45", 404, 250))
        page._w = [_w("0,60", 300, 200), _w("0,64", 200, 300), _w("0,42", 100, 400)]
        valores = [c.value for c in extract_cotas_from_drawing(page, table_x0=900)]
        assert 0.45 in valores and 54.0 not in valores


def test_la_negacion_de_la_izquierda_forma_parte_de_la_nota():
    """«SIN ZÓCALO» llegaba como «ZÓCALO»: la palabra clave perdía el «SIN» que está a su izquierda."""
    from app.modules.quote_engine.cotas_extractor import extract_specs_from_table

    def w(t, x0, x1, top=100):
        return {"text": t, "x0": x0, "x1": x1, "top": top, "bottom": top + 8}

    class Pagina:
        height, width, chars = 800, 600, []
        def __init__(self, ws): self._ws = ws
        def extract_words(self, **kw): return self._ws

    assert extract_specs_from_table(Pagina([w("SIN", 135, 150), w("ZÓCALO", 153, 191)]), 10**9) == ["SIN ZÓCALO"]
    # una palabra lejana no se pega
    assert extract_specs_from_table(Pagina([w("SIN", 20, 35), w("ZÓCALO", 153, 191)]), 10**9) == ["ZÓCALO"]
    # sin negación, igual que antes
    assert extract_specs_from_table(Pagina([w("ZOCALOS", 108, 167), w("DE", 171, 188), w("15", 191, 205)]), 10**9) == ["ZOCALOS DE 15"]
