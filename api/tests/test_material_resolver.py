"""El material se busca por cercanía contra el catálogo REAL: se encuentra el verdadero aunque venga mal escrito,
incompleto o en otro orden, y cuando hay dudas se ofrecen los más parecidos en vez de adivinar."""
import pytest

from app.modules.quote_engine.material_resolver import resolver_material


def _r(t):
    return resolver_material(t)


@pytest.mark.parametrize("texto,esperado", [
    ("Brasil uvatuba", "GRANITO VERDE UBATUBA"),         # el caso de Javi: mal escrito y a medias
    ("uvatuba", "GRANITO VERDE UBATUBA"),
    ("verde uba tuba", "GRANITO VERDE UBATUBA"),
    ("granito verde ubatuba", "GRANITO VERDE UBATUBA"),
    ("blanko norte", "SILESTONE BLANCO NORTE"),          # error de tipeo
    ("norte blanco silestone", "SILESTONE BLANCO NORTE"),  # otro orden
    ("silestone blanco norte", "SILESTONE BLANCO NORTE"),
    ("negro tebas", "SILESTONE NEGRO TEBAS"),
    ("negro absoluto", "GRANITO NEGRO ABSOLUTO"),        # no se confunde con «negro absoluto indio»
    ("fiamatado gris mara", "GRANITO GRIS MARA FIAMATADO - 20MM"),
    ("blanco paloma purastone", "PURASTONE BLANCO PALOMA - 20MM"),
])
def test_encuentra_el_verdadero(texto, esperado):
    r = _r(texto)
    assert r["confiable"], r
    assert r["nombre"].upper().startswith(esperado[:20]) and esperado.split()[1] in r["nombre"].upper(), r


def test_sin_pedir_acabado_gana_la_variante_base():
    assert _r("gris mara")["nombre"] == "GRANITO GRIS MARA EXTRA 2 ESP"   # regla del taller, no Leather ni Fiamatado
    assert "NEGRO BRASIL EXTRA" in _r("negro brasil")["nombre"]


@pytest.mark.parametrize("texto", ["carrara", "marmol carrara", "calacatta", "statuario", "dekton laurent"])
def test_si_hay_varios_parecidos_no_adivina_y_ofrece_los_mas_cercanos(texto):
    r = _r(texto)
    assert not r["confiable"] and r["nombre"] is None
    assert len(r["candidatos"]) >= 2


def test_combinacion_que_no_existe_no_se_resuelve_sola():
    r = _r("silestone negro brasil")  # «negro brasil» es granito: se ofrece, no se asume
    assert not r["confiable"]
    assert any("NEGRO BRASIL" in c["nombre"] for c in r["candidatos"])


def test_basura_no_inventa_nada():
    r = _r("zzzz qqq")
    assert not r["confiable"] and r["candidatos"] == []


def test_brasil_uvatuba_ya_no_da_amarillo_brasil():
    """El buscador del cálculo daba «GRANITO AMARILLO BRASIL» (86 %) sin avisar."""
    assert "AMARILLO" not in (_r("Brasil uvatuba")["nombre"] or "")
