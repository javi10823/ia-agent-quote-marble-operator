"""Lo que el pedido escrito ya dice no se vuelve a preguntar (visto en producción, 29/12).

«…con zócalo trasero de 5 cm. Pileta empotrada que trae el cliente, anafe, con colocación, Rosario.» preguntaba
pileta, zócalo y anafe: sin plano no se cargaban las respuestas, y el lector no entendía esas frases."""
import pytest

from app.modules.quote_engine.precarga_plano import leer_texto
from tests.test_project_inferred_text_only import _new_quote, _patch_pipeline, _reload, _run

PRODUCCION = ("Mesada de cocina 2,00 x 0,60 en Silestone Blanco Norte, con zócalo trasero de 5 cm. "
              "Pileta empotrada que trae el cliente, anafe, con colocación, Rosario.")


def _leido(texto):
    return {(s, v) for s, v, _f, _a in leer_texto(texto) if v is not None}


@pytest.mark.parametrize("texto,esperado", [
    (PRODUCCION, {("zocalo", "Sí, 5 cm"), ("pileta", "Empotrada"), ("anafe", "Sí")}),
    ("con zócalo trasero de 7 cm", {("zocalo", "Sí, 7 cm")}),
    ("Zócalo atrás 5 cm", {("zocalo", "Sí, 5 cm")}),
    ("Pileta empotrada que trae el cliente", {("pileta", "Empotrada")}),
    ("Pileta de apoyo del cliente", {("pileta", "De apoyo")}),
    ("Anafe, con colocación, Rosario", {("anafe", "Sí")}),
    ("Isla 2 x 1 en granito negro brasil, sin zócalo, sin colocación", {("zocalo", "No lleva")}),
    ("Anafe, sin flete", {("anafe", "Sí")}),
])
def test_lo_escrito_se_entiende(texto, esperado):
    assert _leido(texto) == esperado


@pytest.mark.parametrize("texto", [
    "Sin pileta, la trae el cliente",
    "La pileta la trae el cliente",
    "Pileta empotrada o de apoyo, la trae el cliente",
    "Pileta empotrada que trae el cliente a confirmar",
    "Anafe, ver con el arquitecto",
    "Anafe, con colocación a confirmar",
    "No incluye: colocación, anafe",
    "Anafe, mesada de 2 x 0,60 salvo que cambie",
    "Zócalo trasero",
])
def test_ante_la_duda_se_sigue_preguntando(texto):
    assert _leido(texto) == set()


@pytest.mark.asyncio
async def test_el_pedido_de_solo_texto_carga_las_respuestas(client, db_session, monkeypatch):
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "Cliente: Ana · Ambiente: cocina · Plazo: 15 días\r\n\r\n" + PRODUCCION)
    q = await _reload(db_session, qid)
    assert q.quote_breakdown["servicios_por_ambiente"]["cocina"] == {
        "pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": True}
    dudas = {d["servicio"]: d["valor"] for a in (await client.get(f"/api/quotes/{qid}/pedido")).json()["ambientes"]
             for d in a["dudas"]}
    assert dudas["pileta"] == "Empotrada" and dudas["zocalo"] == "Sí, 5 cm" and dudas["anafe"] == "Sí"
    assert dudas["borde"] is None  # no está escrito: se pregunta

    # Contestando solo el borde alcanza para confirmar, y lo escrito queda en el presupuesto.
    r = await client.post(f"/api/quotes/{qid}/pedido/confirmar",
                          json={"ambientes": [{"clave": "cocina", "respuestas": {"borde": "No lleva"}}],
                                "datos": {"plazo": "15 días", "client_name": "Ana", "project": "Ana - Rosario"}})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    q = await _reload(db_session, qid)
    assert q.anafe is True and q.pileta is not None


@pytest.mark.asyncio
async def test_cada_material_del_pedido_recibe_lo_escrito(db_session, monkeypatch):
    from sqlalchemy import select
    from app.models.quote import Quote
    _patch_pipeline(monkeypatch, {})
    qid = await _new_quote(db_session)
    await _run(db_session, qid, "mesada de cocina de 2 x 0,60 en silestone blanco norte o dekton kelya\n"
                                "con zócalo de 5 cm, pileta de apoyo, anafe")
    db_session.expire_all()
    qs = (await db_session.execute(select(Quote).where((Quote.id == qid) | (Quote.parent_quote_id == qid)))).scalars().all()
    assert len(qs) == 2
    for q in qs:
        assert q.quote_breakdown["servicios_por_ambiente"]["cocina"] == {
            "pileta": "De apoyo", "zocalo": "Sí, 5 cm", "anafe": True}
