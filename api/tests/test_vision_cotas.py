"""Cotas por visión en planos sin texto + chequeo contra los m² impresos."""
from app.modules.quote_engine.piece_review import plan_warnings
from app.modules.quote_engine.vision_cotas import area_check, parse_transcription


def _fv(v):
    return {"valor": v, "status": "CONFIRMADO"}


def _dual(areas, *tramos):
    return {"plan_areas_m2": areas, "sectores": [{"id": "s1", "tramos": [
        {"id": f"t{i}", "largo_m": _fv(l), "ancho_m": _fv(a)} for i, (l, a) in enumerate(tramos)
    ]}]}


def test_parseo_cotas_con_posicion_en_pixeles():
    data = {"cotas": [
        {"texto": "1,36", "x": 0.5, "y": 0.25, "vertical": False},
        {"texto": "0,60", "x": 0.1, "y": 0.9, "vertical": True},
    ], "areas_m2": [{"texto": "1,53 m2"}, {"texto": "2,12", "etiqueta": "Total"}]}
    cotas, areas = parse_transcription(data, (1000, 800))
    assert [c.value for c in cotas] == [1.36, 0.6]
    assert (cotas[0].x, cotas[0].y) == (500.0, 200.0) and cotas[1].rotated
    assert areas == [1.53, 2.12]


def test_descarta_implausibles_y_repetidos():
    data = {"cotas": [
        {"texto": "1,36", "x": 0.5, "y": 0.5}, {"texto": "1,36", "x": 0.5, "y": 0.5},  # repetida
        {"texto": "250", "x": 0.2, "y": 0.2},       # no es metro
        {"texto": "1,2", "x": 1.5, "y": 0.2},       # fuera de imagen
        {"texto": "abc", "x": 0.2, "y": 0.2}, "basura", {"texto": "0,9"},  # sin posición
    ]}
    cotas, areas = parse_transcription(data, (100, 100))
    assert [c.value for c in cotas] == [1.36] and areas == []


def test_m2_coinciden_con_el_plano_real():
    # 1,36x0,60 + 0,60x1,19 + 0,98x0,60 = 2,118 vs total impreso 2,12
    d = _dual([1.53, 0.59, 2.12], (1.36, 0.6), (1.19, 0.6), (0.98, 0.6))
    check = area_check(d)
    assert check["ok"] and check["plano_m2"] == 2.12
    assert plan_warnings(d) == []


def test_largo_faltante_avisa_la_diferencia():
    d = _dual([1.53, 0.59, 2.12], (1.36, 0.6), (None, 0.6), (0.98, 0.6))
    check = area_check(d)
    assert not check["ok"] and check["ia_m2"] == 1.4
    assert "1.40 m²" in plan_warnings(d)[0] and "2.12 m²" in plan_warnings(d)[0]


def test_sin_m2_impresos_no_avisa():
    assert area_check(_dual([], (1.0, 1.0))) is None
    assert area_check({"sectores": []}) is None


def test_sin_total_impreso_usa_la_suma():
    d = _dual([1.53, 0.59], (1.36, 0.6), (1.19, 0.6), (0.98, 0.6))
    assert area_check(d)["plano_m2"] == 2.12


def test_cota_que_coincide_con_un_m2_impreso_se_conserva():
    # Plano real: la cota vertical 0,59 y el área "0,59 m2" de la mesada 2 son el mismo número.
    data = {"cotas": [{"texto": "0,59", "x": 0.4, "y": 0.4, "vertical": True}],
            "areas_m2": [{"texto": "0,59 m2"}]}
    cotas, areas = parse_transcription(data, (100, 100))
    assert [c.value for c in cotas] == [0.59] and areas == [0.59]


def test_agranda_planos_chicos_y_deja_los_grandes():
    import io
    from PIL import Image
    from app.modules.quote_engine.vision_cotas import _enlarge_for_reading

    def jpg(w, h):
        b = io.BytesIO(); Image.new("RGB", (w, h), "white").save(b, "JPEG"); return b.getvalue()

    small, big = jpg(800, 600), jpg(3000, 2000)
    out = Image.open(io.BytesIO(_enlarge_for_reading(Image.open(io.BytesIO(small)), small)))
    assert max(out.size) == 2400 and out.size[0] / out.size[1] == 800 / 600
    assert _enlarge_for_reading(Image.open(io.BytesIO(big)), big) == big


def test_parse_notas_limpia_duplicados_y_limita():
    from app.modules.quote_engine.vision_cotas import parse_notas

    data = {"notas": ["Pileta  de apoyo", "Pileta de apoyo", "", None] + [f"nota {i}" for i in range(20)]}
    notas = parse_notas(data)
    assert notas[0] == "Pileta de apoyo"
    assert len(notas) == 20
    assert parse_notas({}) == [] and parse_notas({"notas": None}) == []


# ── Medidas tal como están escritas (".55", "261" en cm, "620" en mm) ──
# Listas copiadas de respuestas reales: Sonnet 5.6 copia la cota sin convertirla.
import pytest


def _leer(*textos):
    data = {"cotas": [{"texto": t, "x": (i % 9) / 10, "y": (i // 9) / 10} for i, t in enumerate(textos)]}
    return sorted(c.value for c in parse_transcription(data, (100, 100))[0])


@pytest.mark.parametrize("textos, esperado", [
    ((".55", ".05", "2.16"), [0.05, 0.55, 2.16]),                    # sin el cero adelante
    (("62", "261", "152", "62"), [0.62, 0.62, 1.52, 2.61]),          # plano en cm
    (("160", "15", "59", "4", "443", "60"), [0.15, 0.59, 0.6, 1.6, 4.43]),  # en cm, "4" es 4 cm
    (("4300", "620", "1500", "620"), [0.62, 0.62, 1.5, 4.3]),        # plano en mm
    (("261 cm", "70 mm", "5 cm"), [0.05, 0.07, 2.61]),               # unidad escrita
])
def test_convierte_cm_y_mm_sin_unidad(textos, esperado):
    assert _leer(*textos) == esperado


@pytest.mark.parametrize("textos, esperado", [
    (("600", "450"), []),                       # ¿mm o cm? no se sabe: en blanco, nunca 6,00 m
    (("620", "1500", "70"), []),                # mm con un zócalo de 70: tampoco se adivina
    (("261", "152"), []),                       # sin ningún fondo que confirme cm
    (("1,36", "0,60", "2,10", "77", "45"), [0.6, 1.36, 2.1]),  # metros: "Curve 77" y "45°" no son cotas
    (("1,36", "2"), [1.36, 2.0]),               # metros con un entero chico, como antes
    (("250", "1,36"), [1.36]),
    (("0.60", "76", "70", "150"), [0.6]),       # metros y cm mezclados: queda como antes
    (("261", "62", "45°"), [0.62, 2.61]),       # un ángulo no es una medida
    (("150", "60", "Curve 77"), [0.6, 1.5]),    # el modelo de la pileta tampoco
    (("550", "450", "70"), []),                 # mueble chico en mm: nunca 5,50 m
    (("580", "420", "50"), []),
    (("550", "450", "70", "70"), []),
    (("1,50 cm", "0,60 cm"), [0.6, 1.5]),       # metros con la unidad mal puesta
    (("2,16 (216 cm)",), [2.16]),
    (("Esp.20", "1,36"), [1.36]),
])
def test_si_no_se_puede_asegurar_la_unidad_no_convierte(textos, esperado):
    assert _leer(*textos) == esperado
