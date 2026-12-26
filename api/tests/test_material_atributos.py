"""Color y textura de los materiales: tabla, descripción del operador y candidatos."""
import json
from pathlib import Path

import pytest

from app.modules.quote_engine import material_atributos as ma
from app.modules.quote_engine.material_resolver import resolver_material

CAT = Path(__file__).resolve().parent.parent / "catalog"


def _tabla():
    return {f["name"]: f for f in json.loads((CAT / "material-atributos.json").read_text(encoding="utf-8"))}


def test_la_tabla_tiene_todos_los_materiales_del_catalogo():
    nombres = set()
    for f in CAT.glob("materials-*.json"):
        nombres |= {i["name"] for i in json.loads(f.read_text(encoding="utf-8"))}
    assert nombres == set(_tabla()), "material nuevo sin fila: correr scripts/generar_atributos_materiales.py"


def test_filas_conocidas():
    t = _tabla()
    assert (t["SILESTONE BLANCO NORTE"]["color"], t["SILESTONE BLANCO NORTE"]["textura"]) == ("blanco", "liso")
    assert (t["GRANITO GRIS MARA EXTRA 2 ESP"]["color"], t["GRANITO GRIS MARA EXTRA 2 ESP"]["textura"]) == ("gris", "granulado")
    assert (t["MARMOL CARRARA EXTRA"]["color"], t["MARMOL CARRARA EXTRA"]["textura"]) == ("blanco", "veteado")
    assert t["SILESTONE CALACATTA GOLD"]["textura"] == "veteado"


def test_un_nombre_de_fantasia_no_se_inventa():
    t = _tabla()
    assert t["DEKTON KELYA 12MM"]["color"] is None and t["DEKTON KELYA 12MM"]["textura"] is None
    assert all(f["origen"] == "inferido del nombre" for f in t.values())


@pytest.mark.parametrize("texto,esperado", [
    ("liso blanco", {"color": "blanco", "textura": "liso", "familia": None}),
    ("dos materiales liso blancos", {"color": "blanco", "textura": "liso", "familia": None}),
    ("negro veteado", {"color": "negro", "textura": "veteado", "familia": None}),
    ("gris granulado", {"color": "gris", "textura": "granulado", "familia": None}),
    ("blanco", {"color": "blanco", "textura": None, "familia": None}),
    ("liso", {"color": None, "textura": "liso", "familia": None}),
])
def test_descripciones(texto, esperado):
    assert ma.pide_atributos(texto) == esperado


@pytest.mark.parametrize("texto", ["carrara", "blanco norte", "negro marquina", "silestone blanco norte", "negro brasil",
                                   "algo inventado xyz", "", "cuarzo con brillitos y vetas raras de color xyz"])
def test_un_nombre_no_es_una_descripcion(texto):
    assert ma.pide_atributos(texto) is None


def test_candidatos_calzan_con_lo_pedido_y_varian_de_familia():
    t = _tabla()
    c = [x["nombre"] for x in ma.candidatos_por_atributos("liso blanco")]
    assert 2 <= len(c) <= 6
    assert all(t[n]["color"] == "blanco" and t[n]["textura"] == "liso" for n in c)
    familias = [n.split()[0] for n in c]
    assert len(set(familias)) >= 3 and max(familias.count(f) for f in set(familias)) <= 2  # no seis de la misma familia


def test_deducir_no_inventa_con_nombres_de_fantasia():
    assert ma.deducir("DEKTON KELYA 12MM", "dekton") == {"color": None, "textura": None}
    assert ma.deducir("SILESTONE KENSHO - 2CM", "silestone") == {"color": None, "textura": None}
    assert ma.deducir("GRANITO CEARA", "granito") == {"color": None, "textura": "granulado"}
    assert ma.deducir("SILESTONE BLANCO NORTE", "silestone") == {"color": "blanco", "textura": "liso"}


def test_el_resolver_ofrece_candidatos_por_color_y_textura_sin_decidir_por_el_operador():
    r = resolver_material("dos materiales liso blancos")
    assert not r["confiable"] and r["nombre"] is None
    t = _tabla()
    assert r["candidatos"] and all(t[c["nombre"]]["color"] == "blanco" for c in r["candidatos"][:4])


def test_los_nombres_siguen_resolviendose_por_nombre():
    assert resolver_material("silestone blanco norte")["confiable"]
    nombres = [c["nombre"] for c in resolver_material("carrara")["candidatos"]]
    assert "MARMOL CARRARA CD" in nombres and "MARMOL CARRARA EXTRA" in nombres


@pytest.mark.asyncio
async def test_sugerencias_del_paso_2_por_descripcion(client):
    r = await client.get("/api/materials/suggest", params={"q": "blancos lisos"})
    t = _tabla()
    ops = r.json()["opciones"]
    assert ops and all(t[o]["color"] == "blanco" for o in ops[:4])


def test_un_material_importado_sin_fila_entra_a_las_busquedas(monkeypatch):
    """Importar materiales nuevos no obliga a regenerar la tabla: se deduce del nombre en el momento."""
    from app.modules.quote_engine import material_resolver as mr

    base = mr._catalogo()
    nuevo = ("SILESTONE BLANCO ARTICO", "silestone")
    monkeypatch.setattr(mr, "_catalogo", lambda: base + [nuevo])
    fila = ma.tabla()[ma._norm(nuevo[0])]
    assert (fila["color"], fila["textura"]) == ("blanco", "liso") and "nuevo" in fila["origen"]
    assert nuevo[0] in [c["nombre"] for c in ma.candidatos_por_atributos("liso blanco", limite=60)]


def test_la_fila_revisada_manda_sobre_la_deduccion(monkeypatch):
    from app.modules.agent.tools import catalog_tool

    real = catalog_tool._load_catalog

    def falso(name):
        if name == "material-atributos":
            return [{"name": "SILESTONE BLANCO NORTE", "color": "beige", "textura": "veteado", "origen": "revisado"}]
        return real(name)

    monkeypatch.setattr(catalog_tool, "_load_catalog", falso)
    f = ma.tabla()[ma._norm("SILESTONE BLANCO NORTE")]
    assert (f["color"], f["textura"], f["origen"]) == ("beige", "veteado", "revisado")


def test_un_material_borrado_del_catalogo_no_se_ofrece(monkeypatch):
    from app.modules.quote_engine import material_resolver as mr

    sin = [x for x in mr._catalogo() if x[0] != "SILESTONE BLANCO NORTE"]
    monkeypatch.setattr(mr, "_catalogo", lambda: sin)
    assert ma._norm("SILESTONE BLANCO NORTE") not in ma.tabla()
    assert "SILESTONE BLANCO NORTE" not in [c["nombre"] for c in ma.candidatos_por_atributos("liso blanco", limite=60)]
