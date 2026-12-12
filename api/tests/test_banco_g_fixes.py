"""Arreglos del banco G01-G06: varios materiales no se pisan, servicios por presupuesto, PDF sin cálculo."""
import pytest

from app.modules.quote_engine.context_requirements import servicios_del_quote, servicios_para_calculo


def _bd(tipos):
    return {"dual_read_result": {"sectores": [{"id": f"s{i}", "tipo": t, "tramos": [{"descripcion": "x"}]} for i, t in enumerate(tipos)]}}


SPA = {"cocina": {"pileta": "Empotrada", "pileta_qty": 1, "zocalo": "Sí", "anafe": True},
       "bano": {"pileta": "De apoyo", "pileta_qty": 1, "zocalo": "No lleva", "anafe": False}}


def test_presupuesto_de_solo_bano_no_paga_anafe_ni_pileta_de_cocina():
    spa = servicios_del_quote(SPA, _bd(["bano"]))
    assert list(spa) == ["bano"]
    agg = servicios_para_calculo(spa)
    assert agg["anafe"] is False and agg["pileta"] == "apoyo"


def test_presupuesto_de_cocina_y_bano_los_conserva_a_los_dos():
    assert set(servicios_del_quote(SPA, _bd(["cocina", "bano"]))) == {"cocina", "bano"}


def test_sin_ambientes_identificables_no_filtra():
    assert servicios_del_quote(SPA, {}) == SPA


@pytest.mark.asyncio
async def test_generate_sin_calculo_da_409(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    db_session.add(Quote(id="gq1", client_name="X", project="Y", material="Granito", status=QuoteStatus.DRAFT,
                         quote_breakdown={"material_name": "Granito"}))
    await db_session.commit()
    r = await client.post("/api/quotes/gq1/generate")
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_hermano_para_material_elige_el_del_material(db_session):
    from app.models.quote import Quote, QuoteStatus
    from app.modules.agent.material_siblings import hermano_para_material
    a = Quote(id="ra", client_name="X", project="Y", material="Silestone Blanco Norte", status=QuoteStatus.DRAFT)
    b = Quote(id="rb", client_name="X", project="Y", material="Granito Gris Mara Extra 2 Esp", status=QuoteStatus.DRAFT, parent_quote_id="ra")
    db_session.add_all([a, b])
    await db_session.commit()
    d, hay = await hermano_para_material(db_session, a, "Granito Gris Mara Extra 2 Esp")
    assert hay and d.id == "rb"
    d, hay = await hermano_para_material(db_session, a, "Silestone Blanco Norte")
    assert d.id == "ra"
    d, hay = await hermano_para_material(db_session, a, "Dekton Entzo")
    assert hay and d is None


def test_bloque_datos_confirmados_lista_lo_contestado_y_no_lo_de_otros_ambientes():
    from types import SimpleNamespace
    from app.modules.quote_engine.context_requirements import bloque_datos_confirmados
    bd = {**_bd(["bano"]), "verified_context_analysis": {"answers": []}, "servicios_por_ambiente": SPA, "localidad": "Rosario"}
    q = SimpleNamespace(quote_breakdown=bd, client_name="Ana", project="Casa", material="Silestone Blanco Norte",
                        localidad="Rosario", anafe=False, pileta=None, colocacion=True)
    t = bloque_datos_confirmados(q)
    assert "NO LOS VUELVAS A PREGUNTAR" in t and "Rosario" in t and "Silestone Blanco Norte" in t
    assert "Bano" in t and "Cocina" not in t


def test_bloque_vacio_si_el_paso_2_no_se_confirmo():
    from types import SimpleNamespace
    from app.modules.quote_engine.context_requirements import bloque_datos_confirmados
    assert bloque_datos_confirmados(SimpleNamespace(quote_breakdown={"localidad": "Rosario"})) == ""


@pytest.mark.parametrize("texto", ["cuarzo blanco con brillitos, travertino", "silestone blanco o granito negro", "algo claro como mármol y liso"])
def test_una_lista_o_descripcion_no_pasa_como_material(texto):
    from app.modules.quote_engine.context_requirements import faltantes
    r = faltantes({"material": texto, "localidad": "Rosario", "client_name": "A", "project": "B", "anafe": False,
                   "pileta": "No lleva", "zocalo": "No lleva", "colocacion": True})
    assert any(f["campo"] == "material" for f in r["faltantes"])


def test_un_material_normal_sigue_pasando():
    from app.modules.quote_engine.context_requirements import faltantes
    r = faltantes({"material": "Silestone Blanco Norte", "localidad": "Rosario", "client_name": "A", "project": "B",
                   "anafe": False, "pileta": "No lleva", "zocalo": "No lleva", "colocacion": True})
    assert not any(f["campo"] == "material" for f in r["faltantes"])
