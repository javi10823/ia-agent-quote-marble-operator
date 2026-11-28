"""Medidas del brief como respaldo al leer planos."""
import pytest

from app.modules.quote_engine.brief_measures import brief_measures_m
from app.modules.quote_engine.plan_anchor_validator import annotate_anchoring


@pytest.mark.parametrize("text,expected", [
    ("mesada 2,40 x 0,60 con zócalo", [2.4, 0.6]),
    ("mesada 2.40x0.60", [2.4, 0.6]),
    ("240 x 60 cm", [2.4, 0.6]),
    ("240x60", [2.4, 0.6]),
    ("isla de 1,8 m", [1.8]),
    ("zócalo de 5 cm", [0.05]),
    ("granito de 20mm, llamame al 341 6922973", []),
    ("2 mesadas en L, 3 bachas", []),
    ("", []),
    (None, []),
])
def test_extrae_medidas(text, expected):
    assert brief_measures_m(text) == expected


def _dual(largo, ancho):
    return {"sectores": [{"id": "s", "tramos": [{
        "id": "t1",
        "largo_m": {"valor": largo, "status": "CONFIRMADO"},
        "ancho_m": {"valor": ancho, "status": "CONFIRMADO"},
    }]}]}


def test_medida_distinta_al_brief_se_marca():
    d = _dual(2.15, 0.6)
    annotate_anchoring(d, brief_measures_m("mesada 2,05 x 0,60"), source="las medidas del brief")
    t = d["sectores"][0]["tramos"][0]
    assert t["largo_m"]["status"] == "UNANCHORED"
    assert "las medidas del brief" in t["largo_m"]["unanchored_reason"]
    assert t["ancho_m"]["status"] == "CONFIRMADO"


def test_medida_igual_al_brief_no_se_marca():
    d = _dual(2.05, 0.6)
    annotate_anchoring(d, brief_measures_m("mesada 2,05 x 0,60"))
    assert d["sectores"][0]["tramos"][0]["largo_m"]["status"] == "CONFIRMADO"
    assert not d.get("requires_human_review")


def test_default_conserva_el_mensaje_anterior():
    d = _dual(1.75, 0.6)
    annotate_anchoring(d, [2.05, 0.6])
    assert "las cotas del plano" in d["sectores"][0]["tramos"][0]["largo_m"]["unanchored_reason"]
