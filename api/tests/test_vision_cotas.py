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
    assert len(notas) == 10
    assert parse_notas({}) == [] and parse_notas({"notas": None}) == []
