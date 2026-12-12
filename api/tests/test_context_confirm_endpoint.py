"""POST /quotes/{id}/context/confirm: el Paso 2 solo se confirma con todos los datos."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import context_requirements as cr


@pytest.fixture(autouse=True)
def _catalogo(monkeypatch):
    monkeypatch.setattr(cr, "_material_valido", lambda n: n == "Silestone Blanco Norte")
    monkeypatch.setattr(cr, "_zona_con_flete", lambda n: n.lower() == "rosario")


async def _seed(db_session, **kw):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name=kw.pop("client_name", "Cliente"), project=kw.pop("project", "Obra"),
                         status=QuoteStatus.DRAFT, quote_breakdown=kw.pop("bd", {"dual_read_result": {"sectores": []}}), **kw))
    await db_session.commit()
    return qid


async def _reload(db_session, qid):
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    return q


@pytest.mark.asyncio
async def test_caso_real_sin_material_ni_localidad_ni_anafe_da_422_y_no_guarda(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/context/confirm", json={})
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "contexto_incompleto"
    assert [f["code"] for f in d["faltantes"]] == ["falta_material", "falta_localidad", "falta_anafe", "falta_pileta", "falta_zocalo"]
    q = await _reload(db_session, qid)
    assert q.material is None and q.localidad is None and "material_name" not in q.quote_breakdown


@pytest.mark.asyncio
async def test_datos_mal_cargados_tampoco_pasan(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/context/confirm",
                          json={"material": "Marmol inventado", "localidad": "Marte", "anafe": False, "pileta": "Empotrada", "zocalo": "No lleva"})
    assert r.status_code == 422
    assert [f["code"] for f in r.json()["detail"]["faltantes"]] == ["material_no_en_catalogo", "localidad_sin_flete"]


@pytest.mark.asyncio
async def test_completo_guarda_columnas_breakdown_y_valores_del_taller(client, db_session):
    qid = await _seed(db_session)
    r = await client.post(f"/api/quotes/{qid}/context/confirm",
                          json={"material": "Silestone Blanco Norte", "localidad": "Rosario", "anafe": True, "pileta": "Integrada", "zocalo": "No lleva"})
    assert r.status_code == 200, r.text
    q = await _reload(db_session, qid)
    assert (q.material, q.localidad, q.anafe) == ("Silestone Blanco Norte", "Rosario", True)
    bd = q.quote_breakdown
    assert bd["material_name"] == "Silestone Blanco Norte" and bd["localidad"] == "Rosario" and bd["anafe"] is True
    assert "dual_read_result" in bd  # no se pisa el despiece
    assert {"colocacion", "plazo", "forma_pago", "tipo_obra"} <= set(bd["context_defaults"])
    assert q.colocacion is True


@pytest.mark.asyncio
async def test_usa_lo_ya_guardado_y_lo_que_el_operador_eligio_gana(client, db_session):
    qid = await _seed(db_session, material="Silestone Blanco Norte", localidad="Rosario", colocacion=False,
                      bd={"anafe": False, "colocacion": False, "pileta": "Empotrada", "zocalo": "No lleva"})
    r = await client.post(f"/api/quotes/{qid}/context/confirm", json={"anafe": True})
    assert r.status_code == 200, r.text
    q = await _reload(db_session, qid)
    assert q.anafe is True and q.colocacion is False  # su colocación "no" se respeta, no se pisa con el default
    assert "colocacion" not in q.quote_breakdown["context_defaults"]


@pytest.mark.asyncio
async def test_presupuesto_inexistente_da_404(client):
    r = await client.post("/api/quotes/no-existe/context/confirm", json={})
    assert r.status_code == 404
