"""Pileta integrada: se cobra su armado (labor.json), no «agujero y pegado». No llama al modelo."""
import copy

import pytest
from sqlalchemy import update

from app.core import company_config
from app.core.config_merge import agregar_claves_nuevas
from app.modules.agent.router import _serialize_residential_calc
from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.calculator import calculate_quote
from app.modules.quote_engine.pileta_tipo import forced_pileta_tipo, integrada_vigente
from app.modules.quote_engine.precarga_plano import leer_texto
from app.modules.quote_engine.recalc_options import apply_options, carry_service_options, completar_integradas, rebuild_input
from app.modules.quote_engine.reparto_plano import recortar_lectura, recortar_servicios
from app.models.quote import Quote, QuoteStatus
from tests.pedido_fixtures import guardar, quote, releer, sector, tramo
from tests.test_emision_bloqueada import _calcular, emisiones  # noqa: F401 (fixture)
from tests.test_plano_ambientes import _bd, pagina  # noqa: F401 (fixture)

MARA, NORTE, PALOMA = "GRANITO GRIS MARA EXTRA 2 ESP", "SILESTONE BLANCO NORTE", "PURASTONE BLANCO PALOMA - 20MM"
PIEZAS = [{"description": "Mesada", "largo": 2.0, "prof": 0.6}]
PRECIOS = {("integrada_recta", False): 393636, ("integrada_a45", False): 462094, ("integrada_desague_oculto", False): 547667,
           ("integrada_recta", True): 462094, ("integrada_a45", True): 564782, ("integrada_desague_oculto", True): 667470}


def _calc(material=NORTE, **extra):
    r = calculate_quote({"client_name": "C", "project": "P", "material": material, "localidad": "Rosario", "plazo": "30 días",
                         "colocacion": True, "pieces": copy.deepcopy(PIEZAS), **extra})
    assert r["ok"], r
    return r


def _piletas(r):
    return {m["description"]: (m["quantity"], m["unit_price"]) for m in r["mo_items"] if "pileta" in m["description"].lower()}


@pytest.mark.parametrize("codigo,sint", PRECIOS)
def test_cada_variante_y_familia(codigo, sint):
    r = _calc("Dekton Kelya" if sint else NORTE, pileta=codigo, pileta_qty=1)
    (nombre, valor), = _piletas(r).items()
    assert nombre.startswith("Armado pileta integrada") and valor == (1, PRECIOS[codigo, sint])
    assert r["pileta"] == codigo and "pileta_integradas" not in r


@pytest.mark.parametrize("material", ["Puraprima", "Laminatto"])
def test_puraprima_y_laminatto_siguen_la_regla_de_las_otras_manos_de_obra(material):
    from app.modules.agent.tools.catalog_tool import _load_catalog

    nombre = _load_catalog(f"materials-{material.lower()}")[0]["name"]
    assert _piletas(_calc(nombre, pileta="empotrada_cliente"))["Agujero y pegado pileta"][1] == 86194
    assert _piletas(_calc(nombre, pileta="integrada"))["Armado pileta integrada recta"][1] == 462094


def test_la_variante_por_defecto_sale_de_la_configuracion(monkeypatch):
    assert "Armado pileta integrada recta" in _piletas(_calc(pileta="integrada"))
    cfg = {**company_config.get_config(), "pileta_integrada": {"variante_por_defecto": "a45"}}
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)
    assert "Armado pileta integrada a 45" in _piletas(_calc(pileta="integrada"))
    assert "Armado pileta integrada recta" in _piletas(_calc(pileta="integrada_recta"))  # la nombrada manda


def test_dos_integradas_mezcla_y_edificio():
    assert _piletas(_calc(pileta="integrada", pileta_qty=2)) == {"Armado pileta integrada recta": (2, 393636)}
    r = _calc(pileta="empotrada_cliente", pileta_qty=1, pileta_integradas={"integrada": 1, "recta": 1, "a45": 1})
    assert {k: v[0] for k, v in _piletas(r).items()} == {
        "Agujero y pegado pileta": 1, "Armado pileta integrada recta": 2, "Armado pileta integrada a 45": 1}
    ed = _calc(pileta="integrada", is_edificio=True)
    assert _piletas(ed)["Armado pileta integrada recta"][1] == round(393636 / 1.05)
    piezas = [{"description": "Mesada con pileta", "largo": 1.0, "prof": 0.6, "quantity": 2},
              {"description": "Vanitory con bacha", "largo": 1.0, "prof": 0.5}]
    ed = _calc(pileta="empotrada_cliente", is_edificio=True, pieces=piezas, pileta_integradas={"recta": 1})
    assert {k: v[0] for k, v in _piletas(ed).items()} == {"Agujero y pegado pileta": 2, "Armado pileta integrada recta": 1}


def test_codigo_sin_precio_avisa(monkeypatch):
    cfg = copy.deepcopy(company_config.get_config())
    cfg.setdefault("labor_skus", {})["pileta_integrada_recta"] = {"normal": "NOEXISTE", "sinterizado": "NOEXISTE"}
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)
    assert any("no tiene precio" in w for w in _calc(pileta="integrada")["warnings"])


# ── el plano de prueba: tres presupuestos ──

@pytest.mark.parametrize("qty_modelo", [None, 1, 2])
@pytest.mark.parametrize("material,claves,esperado", [
    (MARA, ["cocina", "bano"], {"Agujero y pegado pileta": 1, "Armado pileta integrada recta": 1}),
    (NORTE, ["cocina", "isla"], {"Agujero y pegado pileta": 1}),
    (PALOMA, ["isla", "bano"], {"Armado pileta integrada recta": 1})])
def test_plano_de_tres_ambientes(pagina, material, claves, esperado, qty_modelo):  # noqa: F811
    bd, cols = _bd(pagina)
    bd["dual_read_result"] = recortar_lectura(bd["dual_read_result"], claves)
    recortar_servicios(bd, cols, claves)
    spa = cr.servicios_del_quote(bd["servicios_por_ambiente"], bd)
    entrada = {"pileta": "empotrada_cliente", "pileta_qty": qty_modelo}
    cr.aplicar_servicios_a_inputs(entrada, cr.servicios_para_calculo(spa), spa)
    if material == NORTE and qty_modelo == 2:
        esperado = {"Agujero y pegado pileta": 2}  # sin integradas sigue la regla de siempre: no baja lo del modelo
    r = _calc(material, **entrada)
    assert {k: v[0] for k, v in _piletas(r).items()} == esperado
    assert errores_que_bloquean_emision({**r, "servicios_por_ambiente": spa, "dual_read_result": bd["dual_read_result"]}) == []


def test_integrada_con_apoyo():
    agg = cr.servicios_para_calculo({"cocina": {"pileta": "De apoyo"}, "bano": {"pileta": "Integrada a 45", "pileta_qty": 2}})
    assert (agg["pileta"], agg["pileta_qty"], agg["pileta_integradas"]) == ("apoyo", 1, {"integrada_a45": 2})


# ── recalcular, cambiar opciones y derivar a otro material ──

def test_recalcular_y_cambiar_opciones_no_pierde_la_integrada():
    r = _calc(MARA, pileta="empotrada_cliente", pileta_integradas={"integrada": 1})
    data = rebuild_input(r, PIEZAS)
    assert _piletas(calculate_quote(copy.deepcopy(data))) == _piletas(r)
    assert apply_options(data, {"anafe": True, "pileta": "apoyo"}) is None
    assert "Armado pileta integrada recta" in _piletas(calculate_quote(copy.deepcopy(data)))
    assert apply_options(data, {"pileta": ""}) is None
    assert _piletas(calculate_quote(data)) == {}
    solo = rebuild_input(_calc(pileta="integrada"), PIEZAS)
    assert apply_options(solo, {"pileta": "integrada_a45"}) is None
    assert set(_piletas(calculate_quote(solo))) == {"Armado pileta integrada a 45"}


@pytest.mark.parametrize("entrada", [{"pileta": "integrada_a45"}, {"pileta": "empotrada_cliente", "pileta_integradas": {"a45": 1}}])
def test_derivar_a_dekton_elige_el_codigo_de_la_familia(entrada):
    r = _calc(**entrada)
    data = {"pileta": r["pileta"]}
    carry_service_options(r, data)
    completar_integradas(r, data)
    assert _piletas(_calc("Dekton Kelya", **data))["Armado pileta integrada a 45"] == (1, 564782)


def test_derivar_de_un_calculo_viejo_cobra_la_integrada():
    viejo = {**_calc(pileta="empotrada_cliente", pileta_qty=2),
             "servicios_por_ambiente": {"cocina": {"pileta": "Empotrada"}, "bano": {"pileta": "Integrada"}}}
    data = {"pileta": viejo["pileta"], "pileta_qty": 2}
    completar_integradas(viejo, data)
    assert {k: v[0] for k, v in _piletas(_calc("Dekton Kelya", **data)).items()} == {
        "Agujero y pegado pileta": 1, "Armado pileta integrada recta": 1}


# ── plano, pantalla y configuración ──

@pytest.mark.parametrize("texto,valor", [
    ("Bacha integrada", "Integrada"), ("pileta integrada recta", "Integrada recta"), ("Bacha integrada a 45°", "Integrada a 45"),
    ("pileta integrada con desagüe oculto", "Integrada desagüe oculto"), ("bacha integrada redonda", None)])
def test_lee_la_variante_escrita(texto, valor):
    assert [(s, v) for s, v, *_ in leer_texto(texto)] == [("pileta", valor)]


def test_las_opciones_nuevas_llegan_a_la_config_guardada_y_se_excluyen_juntas(monkeypatch):
    from app.modules.quote_engine.pedido import _opciones_de

    db = {"contexto_por_ambiente": {"dudas": {"pileta": {"opciones": ["Empotrada", "De apoyo", "Integrada", "No lleva"]}}}}
    agregar_claves_nuevas(db, cr._ARCHIVO)
    assert {"Integrada a 45", "Integrada desagüe oculto"} <= set(db["contexto_por_ambiente"]["dudas"]["pileta"]["opciones"])
    assert db["pileta_integrada"]["variante_por_defecto"] == "recta" and "pileta_integrada_a45" in db["labor_skus"]
    cfg = {**company_config.get_config(), "contexto_por_ambiente": {
        **cr.contexto_por_ambiente_config(), "opciones_por_ambiente": {"bano": {"pileta": {"excluir": ["Integrada"]}}}}}
    monkeypatch.setattr(company_config, "get_config", lambda: cfg)
    assert _opciones_de("pileta", "bano") == ["Empotrada", "De apoyo", "No lleva"]


def test_etiqueta_en_el_paso_de_calculo():
    from types import SimpleNamespace

    q = SimpleNamespace(id="x", client_name="C", project="P", material=NORTE, localidad="Rosario", notes=None, status=QuoteStatus.DRAFT)
    assert "integrada" in _serialize_residential_calc(_calc(pileta="integrada"), q).piletas.chipLabel
    mezcla = _serialize_residential_calc(_calc(pileta="empotrada_cliente", pileta_integradas={"recta": 1}), q).piletas.chipLabel
    assert "empotrada" in mezcla and "1 integrada" in mezcla


def test_el_modelo_no_cambia_la_integrada_si_el_operador_no_lo_pidio():
    assert integrada_vigente("Integrada a 45", "empotrada_cliente", "sacá el anafe") == "integrada_a45"
    assert integrada_vigente("Integrada a 45", "integrada", "calculá") == "integrada_a45"
    assert integrada_vigente("Integrada", "empotrada_cliente", "que sea empotrada") is None
    assert integrada_vigente("Integrada", "integrada_a45", "integrada a 45") is None
    assert integrada_vigente("integrada_recta", "integrada_a45", "que sea a 45") is None
    assert integrada_vigente("integrada_a45", "integrada", "sumá anafe al baño de la pileta integrada") == "integrada_a45"
    assert integrada_vigente("Empotrada", "empotrada_johnson", "calculá") is None
    assert forced_pileta_tipo("baño con pileta de apoyo y toilette con pileta integrada") is None
    assert forced_pileta_tipo("bacha de apoyo, anafe con hornallas integradas") == "apoyo"


# ── camino del chat y emisión ──

SECTORES = [sector("s1", "cocina", "Cocina", [tramo("Mesada cocina", 2.6, 0.6)]), sector("s2", "bano", "Baño", [tramo("Vanitory", 1.2, 0.5)])]


async def _pedido(db_session, spa=None, sectores=SECTORES, cols=None, **bd):
    q = quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", copy.deepcopy(sectores))
    if spa:
        q.quote_breakdown["servicios_por_ambiente"] = spa
    q.quote_breakdown = {**q.quote_breakdown, **bd}
    for k, v in (cols or {}).items():
        setattr(q, k, v)
    await guardar(db_session, [q])


async def test_chat_mezcla_cobra_cada_una_y_emite(client, db_session, db_engine, emisiones):  # noqa: F811
    await _pedido(db_session, {"cocina": {"pileta": "Empotrada"}, "bano": {"pileta": "Integrada"}})
    await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=2)  # el modelo cuenta las dos juntas
    bd = (await releer(db_engine, "raiz")).quote_breakdown
    assert {k: v[0] for k, v in _piletas(bd).items()} == {"Agujero y pegado pileta": 1, "Armado pileta integrada recta": 1}
    r = await client.post("/api/quotes/raiz/generate")
    assert r.status_code == 200, r.text


async def test_chat_un_ambiente_no_pierde_la_variante(client, db_session, db_engine):
    """Paso 2 común (sin respuestas por ambiente): ni el modelo ni un «sin pileta» del texto la bajan a pegado."""
    await _pedido(db_session, sectores=SECTORES[:1], cols={"pileta": "integrada_a45"}, pileta="Integrada a 45")
    for extra in ({"pileta": "empotrada_cliente"}, {}):
        await _calcular(db_session, **extra)
        bd = (await releer(db_engine, "raiz")).quote_breakdown
        assert _piletas(bd) == {"Armado pileta integrada a 45": (1, 462094)} and bd["pileta"] == "integrada_a45"


@pytest.mark.parametrize("respuesta", ["Integrada", "Integrada a 45"])
async def test_borrador_viejo_no_se_emite_y_el_enviado_queda_como_esta(client, db_session, db_engine, emisiones, respuesta):  # noqa: F811
    await _pedido(db_session, {"bano": {"pileta": respuesta}}, sectores=SECTORES[1:])
    viejo = {**(await releer(db_engine, "raiz")).quote_breakdown, **_calc(pileta="empotrada_cliente")}
    await db_session.execute(update(Quote).where(Quote.id == "raiz").values(quote_breakdown=viejo))
    await db_session.commit()
    r = await client.post("/api/quotes/raiz/generate")
    assert r.status_code == 422 and "integrada" in r.text and emisiones.llamadas == []
    await db_session.execute(update(Quote).where(Quote.id == "raiz").values(status=QuoteStatus.SENT))
    await db_session.commit()
    r = await client.post("/api/quotes/raiz/regenerate")
    assert r.status_code == 200, r.text
    assert (await releer(db_engine, "raiz")).quote_breakdown["total_ars"] == viejo["total_ars"]


def test_pide_la_variante_confirmada():
    r = {**_calc(pileta="integrada_recta"), "servicios_por_ambiente": {"bano": {"pileta": "Integrada a 45"}}}
    assert any("integrada a 45" in e for e in errores_que_bloquean_emision(r))
    r["servicios_por_ambiente"] = {"bano": {"pileta": "Integrada"}}
    assert errores_que_bloquean_emision(r) == []


def test_pdf_y_excel_muestran_el_renglon(tmp_path):
    import zipfile

    import pdfplumber

    from app.modules.agent.tools.document_tool import _generate_excel, _generate_pdf

    r = _calc(MARA, pileta="empotrada_cliente", pileta_integradas={"recta": 1})
    _generate_pdf(tmp_path / "a.pdf", copy.deepcopy(r))
    with pdfplumber.open(tmp_path / "a.pdf") as pdf:
        texto = " ".join(p.extract_text() or "" for p in pdf.pages).lower()
    _generate_excel(tmp_path / "a.xlsx", copy.deepcopy(r))
    with zipfile.ZipFile(tmp_path / "a.xlsx") as z:  # openpyxl no relee el archivo que arma con esta plantilla
        celdas = " ".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml")).lower()
    for t in (texto, celdas):
        assert "armado pileta integrada recta" in t and "agujero y pegado pileta" in t
    assert "393.636" in texto and "393636" in celdas


# ── la variante elegida después del Paso 2 ──

MEZCLA = {"cocina": {"pileta": "Empotrada"}, "bano": {"pileta": "Integrada"}}


@pytest.mark.parametrize("spa,entrada,esperado", [
    ({"bano": {"pileta": "Integrada"}}, {"pileta": "integrada_a45"}, ("integrada_a45", 1, None)),
    ({"bano": {"pileta": "Integrada"}}, {"pileta": "empotrada_cliente"}, ("integrada", 1, None)),
    ({"bano": {"pileta": "Integrada a 45"}}, {"pileta": "integrada_recta"}, ("integrada_a45", 1, None)),
    ({"bano": {"pileta": "Empotrada"}}, {"pileta": "integrada_a45"}, ("empotrada_cliente", 1, None)),
    ({"bano": {"pileta": "Integrada", "pileta_qty": 2}}, {"pileta": "integrada_a45", "pileta_qty": 1}, ("integrada_a45", 2, None)),
    ({"bano": {"pileta": "Integrada", "pileta_qty": 2}}, {"pileta": "integrada_a45", "pileta_integradas": {"recta": 1}},
     ("integrada_a45", 1, {"integrada_recta": 1})),
    ({"bano": {"pileta": "Integrada"}, "toilette": {"pileta": "Integrada a 45"}},
     {"pileta": "integrada_recta", "pileta_integradas": {"a45": 1}}, ("integrada_recta", 1, {"integrada_a45": 1})),
    (MEZCLA, {"pileta": "empotrada_cliente", "pileta_integradas": {"a45": 1}}, ("empotrada_cliente", 1, {"integrada_a45": 1})),
])
def test_integrada_sin_variante_no_pisa_la_ya_nombrada(spa, entrada, esperado):
    cr.aplicar_servicios_a_inputs(entrada, cr.servicios_para_calculo(spa), spa)
    assert (entrada["pileta"], entrada["pileta_qty"], entrada.get("pileta_integradas")) == esperado


async def _bd_de(db_engine, qid="raiz"):
    q = await releer(db_engine, qid)
    return q, q.quote_breakdown


@pytest.mark.parametrize("via", ["opciones", "chat"])
async def test_elegir_a45_sobrevive_al_recalculo_del_chat_y_a_derivar(client, db_session, db_engine, emisiones, via):  # noqa: F811
    await _pedido(db_session, {"bano": {"pileta": "Integrada"}}, sectores=SECTORES[1:], cols={"pileta": "integrada"})
    await _calcular(db_session, pileta="integrada")
    if via == "opciones":
        r = await client.patch("/api/quotes/raiz/options", json={"pileta": "integrada_a45"})
        assert r.status_code == 200, r.text
        assert (await releer(db_engine, "raiz")).pileta == "integrada_a45"
    else:
        await _chat(db_session, "que la pileta sea a 45", pileta="integrada_a45")
    for modelo in ("integrada", "empotrada_cliente", None):
        await _calcular(db_session, **({"pileta": modelo} if modelo else {}))
        assert _piletas((await _bd_de(db_engine))[1]) == {"Armado pileta integrada a 45": (1, 462094)}
    r = await client.post("/api/quotes/raiz/derive-material", json={"material": "Dekton Kelya", "thickness_mm": 20})
    assert r.status_code == 200, r.text
    q, bd = await _bd_de(db_engine, r.json()["quote_id"])
    assert _piletas(bd) == {"Armado pileta integrada a 45": (1, 564782)} and q.pileta == "integrada_a45"
    # el operador nombra otra en el Paso 2: manda la nueva; y si vuelve a «Integrada», no queda la anterior
    for respuesta, renglon in (("Integrada desagüe oculto", "Armado pileta integrada desagüe oculto"), ("Integrada", "Armado pileta integrada recta")):
        r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": "cocina", "respuestas": {"pileta": respuesta}}]})
        assert r.status_code == 200, r.text
        await _calcular(db_session, pileta="integrada")
        assert set(_piletas((await _bd_de(db_engine))[1])) == {renglon}


async def _chat(db_session, mensaje, **extra):
    from app.modules.agent.agent import AgentService

    return await AgentService()._execute_tool("calculate_quote", {
        "client_name": "Javi test", "project": "Javi test - Rosario", "material": NORTE, "localidad": "Rosario", "colocacion": True,
        "pieces": copy.deepcopy(PIEZAS), **extra}, quote_id="raiz", db=db_session, current_user_message=mensaje)


async def test_mezcla_conserva_la_variante_del_bano(client, db_session, db_engine):
    await _pedido(db_session, MEZCLA)
    await _chat(db_session, "la integrada a 45", pileta="empotrada_cliente", pileta_integradas={"a45": 1})
    esperado = {"Agujero y pegado pileta": (1, 65147), "Armado pileta integrada a 45": (1, 462094)}
    assert _piletas((await _bd_de(db_engine))[1]) == esperado
    for extras in ({}, {"pileta_integradas": {"integrada": 1}}, {"pileta_integradas": {"recta": 1}}):
        await _calcular(db_session, pileta="empotrada_cliente", pileta_qty=2, **extras)  # el mensaje no habla de la pileta
        assert _piletas((await _bd_de(db_engine))[1]) == esperado


async def test_cambiar_a_otra_pileta_en_opciones_actualiza_la_columna(client, db_session, db_engine):
    await _pedido(db_session, sectores=SECTORES[1:], cols={"pileta": "integrada"}, pileta="Integrada")
    await _calcular(db_session, pileta="integrada")
    for tipo in ("apoyo", None):
        r = await client.patch("/api/quotes/raiz/options", json={"pileta": tipo})
        assert r.status_code == 200, r.text
        r = await client.post("/api/quotes/raiz/derive-material", json={"material": "Dekton Kelya", "thickness_mm": 20})
        assert r.status_code == 200, r.text
        q, bd = await _bd_de(db_engine, r.json()["quote_id"])
        assert q.pileta == tipo and not any("integrada" in d for d in _piletas(bd)) and bool(_piletas(bd)) == bool(tipo)


# ── Opciones después del Paso 2: manda lo último que eligió el operador ──

PEGADO, APOYO, RECTA = "Agujero y pegado pileta", "Agujero pileta apoyo", "Armado pileta integrada recta"


async def _opciones(client, **cambios):
    r = await client.patch("/api/quotes/raiz/options", json=cambios)
    assert r.status_code == 200, r.text


async def _cantidades(db_engine, qid="raiz"):
    return {k: v[0] for k, v in _piletas((await releer(db_engine, qid)).quote_breakdown).items()}


async def _derivar(client, db_engine):
    r = await client.post("/api/quotes/raiz/derive-material", json={"material": "Dekton Kelya", "thickness_mm": 20})
    assert r.status_code == 200, r.text
    return await _cantidades(db_engine, r.json()["quote_id"])


SOLO_BANO = ({"bano": {"pileta": "Integrada"}}, SECTORES[1:])


@pytest.mark.parametrize("spa,sectores,cambios,esperado", [
    (*SOLO_BANO, {"pileta": "empotrada_cliente"}, {PEGADO: 1}),
    (*SOLO_BANO, {"pileta": "apoyo"}, {APOYO: 1}),
    (*SOLO_BANO, {"pileta": None}, {}),
    (*SOLO_BANO, {"pileta": "integrada_a45"}, {"Armado pileta integrada a 45": 1}),
    ({"bano": {"pileta": "Integrada a 45"}}, SECTORES[1:], {"pileta": "integrada_recta"}, {RECTA: 1}),
    ({"bano": {"pileta": "Integrada", "pileta_qty": 2}}, SECTORES[1:], {"pileta_qty": 1}, {RECTA: 1}),
    # dos ambientes: Opciones cambia la pileta de la cocina y la integrada del baño sigue
    (MEZCLA, SECTORES, {"pileta": "apoyo"}, {APOYO: 1, RECTA: 1}),
    (MEZCLA, SECTORES, {"pileta": None}, {}),
    ({"cocina": {"pileta": "No lleva"}, "bano": {"pileta": "Integrada"}}, SECTORES, {"pileta": "empotrada_cliente"}, {PEGADO: 1}),
])
@pytest.mark.parametrize("via", ["generate", "validate", "regenerate"])
async def test_opciones_manda_sobre_el_paso_2(client, db_session, db_engine, emisiones, spa, sectores, cambios, esperado, via):  # noqa: F811
    await _pedido(db_session, spa, sectores=sectores, cols={"pileta": "integrada"})
    await _calcular(db_session, pileta="integrada")
    await _opciones(client, **cambios)
    assert await _cantidades(db_engine) == esperado
    r = await client.post(f"/api/quotes/raiz/{via}")
    assert r.status_code == 200, r.text
    assert await _derivar(client, db_engine) == esperado
    # recalcular por el chat no trae de vuelta lo del Paso 2, y lo contestado en cada ambiente sigue guardado
    await _calcular(db_session, pileta="integrada", pileta_qty=2)
    assert await _cantidades(db_engine) == esperado
    assert (await releer(db_engine, "raiz")).quote_breakdown["servicios_por_ambiente"] == spa


async def test_johnson_en_opciones_conserva_el_modelo(client, db_session, db_engine, emisiones):  # noqa: F811
    await _pedido(db_session, SOLO_BANO[0], sectores=SOLO_BANO[1])
    await _calcular(db_session, pileta="integrada")
    sku = (await client.get("/api/quotes/raiz/options")).json()["pileta_modelos"][0]["sku"]
    await _opciones(client, pileta="empotrada_johnson", pileta_sku=sku)
    antes = (await releer(db_engine, "raiz")).quote_breakdown["sinks"]
    await _calcular(db_session)
    assert antes and (await releer(db_engine, "raiz")).quote_breakdown["sinks"] == antes
    assert (await client.post("/api/quotes/raiz/generate")).status_code == 200


@pytest.mark.parametrize("spa,sectores", [SOLO_BANO, (MEZCLA, SECTORES)])
async def test_cambiar_la_pileta_en_el_paso_2_despues_de_opciones(client, db_session, db_engine, spa, sectores):
    """La última elección es la del Paso 2: Opciones deja de mandar, aunque se vuelva a la respuesta de antes."""
    await _pedido(db_session, spa, sectores=sectores)
    await _calcular(db_session, pileta="integrada")
    original = await _cantidades(db_engine)
    await _opciones(client, pileta="apoyo")
    clave = next(e["clave"] for e in (await client.get("/api/quotes/raiz/pedido")).json()["ambientes"] if e["sub_ambiente"] == "bano")
    for respuesta in ("No lleva", "Integrada"):
        r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [{"clave": clave, "respuestas": {"pileta": respuesta}}]})
        assert r.status_code == 200, r.text
    await _calcular(db_session, pileta="apoyo")
    assert await _cantidades(db_engine) == original
    assert "pileta_opciones" not in (await releer(db_engine, "raiz")).quote_breakdown


@pytest.mark.parametrize("spa,sectores,cambio,esperado", [
    (*SOLO_BANO, "apoyo", {APOYO: 1}), (*SOLO_BANO, "integrada_a45", {"Armado pileta integrada a 45": 1}),
    (MEZCLA, SECTORES, "apoyo", {APOYO: 1, RECTA: 1})])
async def test_confirmar_el_paso_2_por_otro_dato_no_pisa_opciones(client, db_session, db_engine, spa, sectores, cambio, esperado):
    spa = {k: {**v, "zocalo": "No lleva", "anafe": "No", "borde": "No lleva"} for k, v in spa.items()}
    await _pedido(db_session, spa, sectores=sectores)
    await _calcular(db_session, pileta="integrada")
    await _opciones(client, pileta=cambio)
    r = await client.post("/api/quotes/raiz/pedido/confirmar", json={"datos": {"cliente": "Otro nombre"}})
    assert r.status_code == 200, r.text
    assert await _derivar(client, db_engine) == esperado
    await _calcular(db_session, pileta="integrada")
    assert await _cantidades(db_engine) == esperado


async def test_dos_ambientes_en_un_solo_patch_guarda_los_dos(client, db_session, db_engine):
    await _pedido(db_session, {"cocina": {"pileta": "Empotrada"}, "bano": {"pileta": "Integrada"}})
    claves = {e["sub_ambiente"]: e["clave"] for e in (await client.get("/api/quotes/raiz/pedido")).json()["ambientes"]}
    r = await client.patch("/api/quotes/raiz/pedido", json={"ambientes": [
        {"clave": claves["cocina"], "respuestas": {"pileta": "De apoyo"}}, {"clave": claves["bano"], "respuestas": {"pileta": "No lleva"}}]})
    assert r.status_code == 200, r.text
    spa = (await releer(db_engine, "raiz")).quote_breakdown["servicios_por_ambiente"]
    assert (spa["cocina"]["pileta"], spa["bano"]["pileta"]) == ("De apoyo", "No lleva")
