"""Todo pedido nuevo nace con `bd.ambiente` (D), sin la «y» pegada al material (E) y por los demás caminos (F).

El pedido de Javi del 18/12, con el chip y los «\\r\\n» reales, pasa por el agente de punta a punta con dobles (sin
modelos): el análisis de contexto y el parser de medidas son falsos, el splitter y el resto son los de verdad."""
import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import brief_splitter as bs
from tests.test_project_inferred_text_only import _new_quote, _patch_pipeline, _reload, _run

CHIP = "Cliente: javier olivieri · Ambiente: cocina · Plazo: 3 semanas\r\n\r\n"
PRODUCCION = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal y isla en mismo material de 1 x 1 metros. "
                     "y vanitory de 1 metro x 0,60 en marmol blanco")


@pytest.fixture(autouse=True)
def _sin_ia_en_el_splitter(monkeypatch):
    """El reparto por IA (último recurso) falla: lo que no se parte con certeza va a UN ambiente."""
    original = bs.split_brief

    async def _falla(_numbered):
        raise RuntimeError("sin modelos en los tests")

    async def _split(text, llm=None):
        return await original(text, llm=_falla)

    monkeypatch.setattr(bs, "split_brief", _split)


async def _familia(db_session, raiz):
    db_session.expire_all()
    rows = (await db_session.execute(select(Quote).where((Quote.id == raiz) | (Quote.parent_quote_id == raiz)))).scalars().all()
    return sorted(rows, key=lambda q: (q.quote_breakdown or {}).get("ambiente", {}).get("orden", 0))


# ── D: ningún pedido nuevo sin ambiente ───────────────────────────────────
@pytest.mark.asyncio
async def test_el_pedido_de_produccion_da_cocina_y_bano_con_su_ambiente_y_sin_la_y(db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, PRODUCCION)
    cocina, bano = await _familia(db_session, qid)
    assert cocina.id == qid
    assert cocina.quote_breakdown["ambiente"]["clave"] == "cocina" and bano.quote_breakdown["ambiente"]["clave"] == "bano"
    assert cocina.material == "Granito Negro Boreal"  # sin « y»
    assert bano.material.lower().startswith("marmol blanco")
    assert cocina.quote_kind == "obra_material" and bano.parent_quote_id == qid


@pytest.mark.asyncio
async def test_isla_sin_material_ni_mismo_no_se_adivina_y_queda_en_un_ambiente_nunca_en_la_vista_vieja(client, db_session, monkeypatch):
    texto = CHIP + ("Mesada de cocina de 2 x 0,60 en granito negro boreal y isla de 1 x 1 "
                    "y vanitory de 1 metro x 0,60 en marmol blanco")
    assert bs.alternativas_por_linea(texto) is None  # el splitter no adivina el material de la isla
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, texto)
    q = await _reload(db_session, qid)
    assert q.quote_breakdown["ambiente"]["clave"] == "cocina"  # un solo ambiente con lo que haya
    assert q.quote_kind != "obra_material"  # no se armaron «otros materiales»
    assert (await client.get(f"/api/quotes/{qid}/pedido")).json()["vista"] == "nueva"


@pytest.mark.asyncio
async def test_un_ambiente_y_un_material_va_a_la_pantalla_nueva(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "Cliente: Ana · Ambiente: Baño · Plazo: 30 días\r\n\r\nvanitory de 1 x 0,55 en silestone blanco norte")
    q = await _reload(db_session, qid)
    assert q.quote_breakdown["ambiente"] == {"clave": "bano", "etiqueta": "Baño", "orden": 1, "orden_material": 0}
    assert q.material.lower() == "silestone blanco norte"
    j = (await client.get(f"/api/quotes/{qid}/pedido")).json()
    assert j["vista"] == "nueva" and [a["clave"] for a in j["ambientes"]] == ["bano"]


@pytest.mark.asyncio
async def test_sin_ambiente_en_el_brief_ni_en_el_chip_se_usa_el_ambiente_por_defecto_de_la_config(db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "mesada de 2.30 x 0.60 en silestone blanco norte")
    assert (await _reload(db_session, qid)).quote_breakdown["ambiente"]["clave"] == "cocina"


@pytest.mark.asyncio
async def test_una_charla_no_se_convierte_en_pedido(db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "hola, cambiá el cliente a Juan")
    assert "ambiente" not in ((await _reload(db_session, qid)).quote_breakdown or {})


@pytest.mark.asyncio
async def test_una_obra_que_ya_tenia_el_presupuesto_no_se_pisa(db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session, project="Casa Lopez")
    await _run(db_session, qid, "mesada de 2.30 x 0.60 en silestone blanco norte")
    q = await _reload(db_session, qid)
    assert q.project == "Casa Lopez" and "project_source" not in q.quote_breakdown


@pytest.mark.asyncio
async def test_con_la_llave_apagada_el_pedido_nuevo_sigue_con_la_vista_de_antes(client, db_session, monkeypatch):
    monkeypatch.setattr("app.modules.quote_engine.context_requirements.vista_por_ambientes_activa", lambda: False)
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "mesada de 2.30 x 0.60 en silestone blanco norte")
    assert "ambiente" not in (await _reload(db_session, qid)).quote_breakdown
    assert (await client.get(f"/api/quotes/{qid}/pedido")).json() == {"vista": "vieja"}


@pytest.mark.asyncio
async def test_un_pedido_viejo_sin_ambiente_sigue_con_la_vista_vieja(client, db_session):
    db_session.add(Quote(id="viejo", client_name="X", project="p", material="Silestone", status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": {"sectores": []}}))
    await db_session.commit()
    assert (await client.get("/api/quotes/viejo/pedido")).json() == {"vista": "vieja"}


# ── D, puro: asignar_ambientes / split_unico ──────────────────────────────
def test_split_unico_es_una_seccion_con_todo_el_brief_y_su_ambiente():
    sp = bs.split_unico(PRODUCCION)
    assert len(sp.secciones) == 1 and sp.secciones[0].ambiente_clave == "cocina"
    assert sp.section_text(0) == PRODUCCION.replace("\r\n", "\n")
    assert bs.split_unico("hola") is None


def test_el_ambiente_sale_del_renglon_si_no_del_chip_si_no_de_la_config():
    assert bs.split_unico("Cliente: A · Ambiente: cocina · Plazo: 3\n\nvanitory 1 x 0,5 en granito negro boreal").secciones[0].ambiente_clave == "bano"
    assert bs.split_unico("Cliente: A · Ambiente: lavadero · Plazo: 3\n\nmesada 1 x 0,5 en granito negro boreal").secciones[0].ambiente_clave == "lavadero"
    assert bs.split_unico("mesada 1 x 0,5 en granito negro boreal").secciones[0].ambiente_clave == "cocina"


def test_el_ambiente_por_defecto_sale_de_la_config(monkeypatch):
    from app.modules.quote_engine import context_requirements as cr

    base = cr.contexto_por_ambiente_config()
    monkeypatch.setattr(cr, "contexto_por_ambiente_config", lambda: {**base, "ambiente_por_defecto": "lavadero"})
    assert bs.split_unico("mesada 1 x 0,5 en granito negro boreal").secciones[0].ambiente_clave == "lavadero"


def test_las_opciones_del_mismo_ambiente_comparten_clave_y_se_ordenan():
    sp = bs.Split(lineas=["cocina 2 x 0,6 en A o B"], chips=[], comun=[], secciones=[
        bs.Section(nombre="", material="A", lineas=[0], alternativa=True),
        bs.Section(nombre="", material="B", lineas=[0], alternativa=True)])
    bs.asignar_ambientes(sp)
    assert [(s.ambiente_clave, s.ambiente_orden, s.orden_material) for s in sp.secciones] == [("cocina", 1, 0), ("cocina", 1, 1)]


def test_dos_secciones_distintas_del_mismo_ambiente_son_cocina_y_cocina_2():
    sp = bs.Split(lineas=["cocina 1 x 1 en A", "cocina 2 x 1 en B"], chips=[], comun=[], secciones=[
        bs.Section(nombre="", material="A", lineas=[0]), bs.Section(nombre="", material="B", lineas=[1])])
    bs.asignar_ambientes(sp)
    assert [(s.ambiente_clave, s.ambiente_orden) for s in sp.secciones] == [("cocina", 1), ("cocina-2", 2)]


# ── E: el material sin la «y» ─────────────────────────────────────────────
def test_los_conectores_del_final_no_son_parte_del_material():
    assert bs.quitar_conectores_finales("granito negro boreal y") == "granito negro boreal"
    assert bs.quitar_conectores_finales("granito negro boreal y de") == "granito negro boreal"
    assert bs.quitar_conectores_finales("granito yeso") == "granito yeso"


def test_la_extraccion_del_texto_ya_no_deja_la_y():
    from app.modules.agent.agent import _extract_quote_info

    info = _extract_quote_info("Mesada de cocina de 2 x 0,60 en granito negro boreal y isla en mismo material de 1 x 1 metros")
    assert info["material"].lower() == "granito negro boreal"


@pytest.mark.asyncio
async def test_en_un_hermano_por_ambiente_manda_el_material_de_la_seccion():
    from app.modules.agent import material_siblings as ms

    sp = bs.alternativas_por_linea(PRODUCCION)

    async def parse_card(text, material, project):
        parse_card.material = material
        return {"sectores": [{"id": "s1", "tipo": "bano", "tramos": []}]}

    async def build_context(*a, **k):
        return {}

    r = await ms._build_one(sp, 1, {"client_name": "x", "project": ""}, parse_card=parse_card, build_context=build_context,
                            extract_info=lambda t: {"material": "Marmol Blanco Y"}, cfg={})
    assert r["material"] == sp.secciones[1].material and parse_card.material == sp.secciones[1].material


# ── F: los otros caminos que crean presupuestos ───────────────────────────
@pytest.mark.asyncio
async def test_confirmar_el_paso_2_con_un_material_extra_deja_al_clon_en_su_ambiente(client, db_session):
    card = {"sectores": [{"id": "s1", "tipo": "bano", "tramos": [{"descripcion": "vanitory", "largo_m": {"valor": 1.0}, "ancho_m": {"valor": 0.55}}]}]}
    db_session.add(Quote(id="amb1", client_name="Juan", project="Baño", material="Silestone Blanco Norte", localidad="Rosario",
                         status=QuoteStatus.DRAFT, messages=[],
                         quote_breakdown={"dual_read_result": card, "brief_original": "vanitory",
                                          "ambiente": {"clave": "bano", "etiqueta": "Baño", "orden": 2, "orden_material": 0}}))
    await db_session.commit()
    body = {"client_name": "Juan", "project": "Baño", "material": "Silestone Blanco Norte", "localidad": "Rosario",
            "pileta": "No lleva", "zocalo": "No lleva", "colocacion": True, "anafe": False, "tipo_obra": "particular",
            "materiales_extra": ["Purastone Blanco Paloma"]}
    r = await client.post("/api/quotes/amb1/context/confirm", json=body)
    assert r.status_code == 200, r.text
    hijo = (await db_session.execute(select(Quote).where(Quote.parent_quote_id == "amb1"))).scalars().one()
    assert hijo.quote_breakdown["ambiente"] == {"clave": "bano", "etiqueta": "Baño", "orden": 2, "orden_material": 1}


@pytest.mark.asyncio
async def test_las_opciones_de_un_plano_siguen_al_ambiente_de_la_base(db_session):
    from app.modules.quote_engine.material_options import create_option_quotes

    base = Quote(id="o1", client_name="C", project="P", material="PURASTONE PRIMA", status="draft", messages=[])
    db_session.add(base)
    await db_session.commit()
    amb = {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 0, "elegir_material": True}
    bd = {"material_name": "PURASTONE PRIMA", "ambiente": amb}

    def _calc(inp):
        return {"ok": True, "material_name": inp["material"].upper(), "total_ars": 1, "total_usd": 0}

    creadas, _ = await create_option_quotes(db_session, base, {"material": "x"}, bd, ["PURASTONE BLANCO PALOMA", "DEKTON KELYA"],
                                            calculate=_calc)
    await db_session.commit()
    hijos = [await db_session.get(Quote, c["id"]) for c in creadas]
    assert [h.quote_breakdown["ambiente"] for h in hijos] == [
        {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 1},
        {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 2}]


def test_la_pieza_que_se_llama_isla_es_de_la_isla_aunque_la_ia_la_haya_marcado_cocina():
    from app.modules.quote_engine.text_parser import parsed_pieces_to_card

    card = parsed_pieces_to_card({"pieces": [
        {"description": "Mesada cocina", "largo": 2.0, "prof": 0.6, "ambiente": "cocina"},
        {"description": "Mesada isla", "largo": 1.0, "prof": 1.0, "ambiente": "cocina"}]})
    assert [(s["tipo"], len(s["tramos"])) for s in card["sectores"]] == [("cocina", 1), ("isla", 1)]


@pytest.mark.asyncio
async def test_al_recalcular_las_opciones_cada_una_conserva_su_lugar_en_el_ambiente(db_session):
    from app.modules.quote_engine.material_options import resync_option_quotes

    base = Quote(id="rs0", client_name="C", project="P", material="A", status="draft", messages=[])
    hija = Quote(id="rs1", client_name="C", project="P", material="B", status="draft", messages=[], comparison_group_id="rs0",
                 quote_breakdown={"ambiente": {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 1}})
    db_session.add_all([base, hija])
    await db_session.commit()
    bd = {"ambiente": {"clave": "cocina", "etiqueta": "Cocina", "orden": 1, "orden_material": 0}}
    n = await resync_option_quotes(db_session, base, {"material": "x"}, bd,
                                   calculate=lambda i: {"ok": True, "material_name": "B", "total_ars": 5, "total_usd": 0})
    await db_session.commit()
    assert n == 1 and (await db_session.get(Quote, "rs1")).quote_breakdown["ambiente"]["orden_material"] == 1
