"""El caso de Javi del 11/12/2026, de punta a punta y SIN llamar a ningún modelo.

Brief: «Cliente: pepe juano · Ambiente: cocina · Plazo: 2 semanas / mesada de 2,50 x 0,60 e isla de 2,20 x 1
en silestone blanco norte y en negro brasil, con colocacion». Los seis puntos que marcó:
1) el panel dice «Armando el despiece»         → web/tests/unit/briefProgress.test.ts
2) los DOS materiales se arman                  → test_dos_materiales_y_el_segundo_es_granito
3) el zócalo se pregunta como los demás          → test_zocalo_y_pileta_se_preguntan_y_bloquean
4) el plazo es el del taller, no el del cliente  → test_el_plazo_es_el_del_taller
5) lo contestado en uno vale para el otro        → test_lo_contestado_pasa_al_otro_material
6) la pileta se pregunta como el zócalo          → (mismo test que 3)
"""
import asyncio
import uuid

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.agent import material_siblings as ms
from app.modules.quote_engine import context_requirements as cr
from app.modules.quote_engine.brief_splitter import alternativas_split, split_brief

BRIEF = (
    "Cliente: pepe juano · Ambiente: cocina · Plazo: 2 semanas\n\n"
    "mesada de 2,50 x 0,60 e isla de 2,20 x 1 … en silestone blanco norte y en negro brasil, con colocacion"
)


@pytest.fixture(autouse=True)
def _catalogo(monkeypatch):
    monkeypatch.setattr(cr, "_material_valido", lambda n: "negro brasil" in n.lower() or "blanco norte" in n.lower())
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: n.lower() == "rosario")


def _card():
    return {"sectores": [{"id": "s1", "tipo": "cocina", "tramos": [
        {"id": "t1", "descripcion": "Mesada", "largo_m": {"valor": 2.5, "status": "CONFIRMADO"},
         "ancho_m": {"valor": 0.6, "status": "CONFIRMADO"}, "quantity": 1, "zocalos": [], "frentin": [], "regrueso": []},
        {"id": "t2", "descripcion": "Isla", "largo_m": {"valor": 2.2, "status": "CONFIRMADO"},
         "ancho_m": {"valor": 1.0, "status": "CONFIRMADO"}, "quantity": 1, "zocalos": [], "frentin": [], "regrueso": []},
    ], "m2_total": {"valor": 3.7}}]}


async def _par(db_session):
    """El presupuesto principal (Silestone) y su hermano (Granito), como los deja el flujo de texto."""
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    db_session.add(Quote(id=a, client_name="pepe juano", project="cocina", material="Silestone Blanco Norte",
                         status=QuoteStatus.DRAFT,
                         quote_breakdown={"dual_read_result": {**_card(), "otros_presupuestos": [{"id": b, "material": "Granito Negro Brasil Extra"}]},
                                          "brief_original": BRIEF}))
    db_session.add(Quote(id=b, client_name="pepe juano", project="cocina", material="Granito Negro Brasil Extra",
                         status=QuoteStatus.DRAFT, parent_quote_id=a, quote_kind="obra_material",
                         quote_breakdown={"dual_read_result": _card(), "brief_original": BRIEF}))
    await db_session.commit()
    return a, b


def test_dos_materiales_y_el_segundo_es_granito():
    """Punto 2: «silestone … y en negro brasil» son DOS presupuestos; el segundo es granito, no «Silestone Negro Brasil»."""
    sp = alternativas_split(BRIEF)
    assert [s.material for s in sp.secciones] == ["Silestone Blanco Norte", "Granito Negro Brasil Extra"]
    # ... por el camino real del agente, sin llamar a la IA
    async def sin_ia(_):
        raise AssertionError("no debería llamar a la IA")
    sp2 = asyncio.run(split_brief(BRIEF, llm=sin_ia))
    assert len(sp2.secciones) == 2
    # cada material lleva mesada Y isla
    for i in range(2):
        t = sp2.section_text(i).lower()
        assert "2,50 x 0,60" in t and "isla de 2,20" in t


@pytest.mark.asyncio
async def test_el_hermano_usa_el_material_de_su_seccion_aunque_la_extraccion_diga_otra_cosa():
    """«Negro Brasil» a secas (como lo saca la extracción del renglón) no se encuentra en el catálogo."""
    sp = alternativas_split(BRIEF)

    async def parse_card(text, material, project):
        parse_card.material = material
        return _card()

    async def build_context(*a, **k):
        return {}

    r = await ms._build_one(sp, 1, {"client_name": "pepe juano", "project": "cocina"}, parse_card=parse_card,
                            build_context=build_context, extract_info=lambda t: {"material": "Negro Brasil"}, cfg={})
    assert r["material"] == "Granito Negro Brasil Extra"


def test_el_plazo_es_el_del_taller(monkeypatch):
    """Punto 4: el análisis del brief dice «2 semanas» (14 días); el plazo que se asume es el de la config."""
    import app.modules.quote_engine.context_analyzer as ca

    async def analisis_con_14_dias(_brief):
        return {**ca.EMPTY_SCHEMA, "demora_dias": 14, "client_name": "pepe juano", "colocacion": True}

    monkeypatch.setattr(ca, "analyze_brief", analisis_con_14_dias)
    ctx = asyncio.run(ca.build_context_analysis(BRIEF, {"client_name": "pepe"}, _card(), {"default_delivery_days": "30 días"}))
    demora = next(a for a in ctx["assumptions"] if a["field"] == "Demora")
    assert demora["value"] == "30 días" and demora["source"] == "config_default"


@pytest.mark.asyncio
async def test_zocalo_y_pileta_se_preguntan_y_bloquean(client, db_session):
    """Puntos 3 y 6: sin decir zócalo ni pileta no se puede confirmar el Paso 2, igual que con la localidad."""
    a, _ = await _par(db_session)
    r = await client.post(f"/api/quotes/{a}/context/confirm", json={"localidad": "Rosario", "anafe": True})
    assert r.status_code == 422
    codes = [f["code"] for f in r.json()["detail"]["faltantes"]]
    assert "falta_zocalo" in codes and "falta_pileta" in codes


@pytest.mark.asyncio
async def test_lo_contestado_pasa_al_otro_material(client, db_session):
    """Punto 5 (y 3, 6): lo que se contesta en el principal llega al hermano: localidad (flete), anafe, pileta, zócalo."""
    a, b = await _par(db_session)
    r = await client.post(f"/api/quotes/{a}/context/confirm", json={
        "localidad": "Rosario", "anafe": True, "pileta": "Integrada", "zocalo": "Sí, 5 cm"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    for qid in (a, b):
        q = await db_session.get(Quote, qid)
        bd = q.quote_breakdown
        assert bd.get("localidad") == "Rosario" or q.localidad == "Rosario", qid
        assert q.anafe is True, qid
        assert bd["zocalo"] == "Sí, 5 cm" and bd["pileta"] == "Integrada", qid
        tramos = bd["dual_read_result"]["sectores"][0]["tramos"]
        assert tramos[0]["zocalos"] and tramos[0]["zocalos"][0]["alto_m"] == 0.05  # la mesada lleva zócalo trasero
        assert tramos[1]["zocalos"] == []  # la isla no
    assert (await db_session.get(Quote, b)).localidad == "Rosario"


@pytest.mark.asyncio
async def test_zocalo_no_lleva_no_agrega_nada_y_pileta_no_lleva_no_cobra(client, db_session):
    a, _ = await _par(db_session)
    r = await client.post(f"/api/quotes/{a}/context/confirm", json={
        "localidad": "Rosario", "anafe": False, "pileta": "No lleva", "zocalo": "No lleva"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    q = await db_session.get(Quote, a)
    assert q.pileta is None and q.quote_breakdown["pileta_qty_cero"] is True
    assert q.quote_breakdown["zocalo"] == "No lleva"
    assert all(t["zocalos"] == [] for t in q.quote_breakdown["dual_read_result"]["sectores"][0]["tramos"])


def test_materiales_mal_escritos_se_detectan_por_cercania_con_el_catalogo():
    """«brasil uvatuba» (Verde Ubatuba) no está en ninguna lista fija: se reconoce contra el catálogo."""
    sp = alternativas_split("mesada de 2 x 0,6 en brasil uvatuba o silestone blanco norte")
    assert [s.material for s in sp.secciones] == ["Granito Verde Ubatuba", "Silestone Blanco Norte"]
    sp = alternativas_split("mesada en uvatuba y blanko norte")
    assert [s.material for s in sp.secciones] == ["Granito Verde Ubatuba", "Silestone Blanco Norte"]
    # «norte» de «zona norte» no es un material
    assert alternativas_split("obra en zona norte, mesada de 2 x 0,6 en silestone blanco norte") is None


def test_si_el_material_es_dudoso_el_paso_2_pregunta_con_opciones():
    f = cr.faltantes({"client_name": "x", "project": "y", "material": "carrara", "localidad": "Rosario",
                      "anafe": False, "pileta": "No lleva", "zocalo": "No lleva"})
    mat = next(x for x in f["faltantes"] if x["campo"] == "material")
    assert mat["code"] == "material_ambiguo" and len(mat["opciones"]) >= 2
    f2 = cr.faltantes({"client_name": "x", "project": "y", "material": "Brasil uvatuba", "localidad": "Rosario",
                       "anafe": False, "pileta": "No lleva", "zocalo": "No lleva"})
    assert not [x for x in f2["faltantes"] if x["campo"] == "material"]  # claro: no pregunta
