"""Bandeja de pedidos de Gmail: parseo, clasificación validada, dedupe y endpoints."""
import base64
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.gmail_connection import GmailConnection
from app.models.gmail_message import GmailMessage
from app.modules.gmail import classify, client, oauth, parse, sync


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _raw(mid="m1", subject="Presupuesto cocina", body="Necesito mesada de 2,40 x 0,60", attach=True):
    parts = [{"mimeType": "text/plain", "filename": "", "body": {"data": _b64(body)}}]
    if attach:
        parts.append({"mimeType": "application/pdf", "filename": "plano.pdf",
                      "body": {"attachmentId": "att1", "size": 12345}})
    return {"id": mid, "threadId": "t" + mid, "snippet": body[:50], "internalDate": "1790000000000",
            "payload": {"headers": [
                {"name": "From", "value": "Laura Gómez <laura@estudio.com>"},
                {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Sat, 29 Nov 2026 10:00:00 -0300"}],
                "mimeType": "multipart/mixed", "parts": parts}}


def test_parsea_remitente_asunto_cuerpo_y_adjuntos():
    m = parse.parse_message(_raw())
    assert (m["from_name"], m["from_email"], m["subject"]) == ("Laura Gómez", "laura@estudio.com", "Presupuesto cocina")
    assert "2,40 x 0,60" in m["body"]
    assert m["attachments"] == [{"filename": "plano.pdf", "mime": "application/pdf", "size": 12345, "attachment_id": "att1"}]
    assert m["received_at"].year == 2026


def test_cuerpo_solo_html_se_limpia_y_se_acota():
    raw = _raw(attach=False)
    raw["payload"]["parts"] = [{"mimeType": "text/html", "filename": "",
                                "body": {"data": _b64("<style>x{}</style><p>Hola <b>mesada</b></p>" + "a" * 5000)}}]
    body = parse.parse_message(raw)["body"]
    assert body.startswith("Hola mesada") and "<" not in body and len(body) <= parse.MAX_BODY_CHARS


def test_fecha_invalida_cae_a_internaldate():
    raw = _raw()
    raw["payload"]["headers"][2]["value"] = "basura"
    assert parse.parse_message(raw)["received_at"].year == 2026


def test_clasificacion_valida_y_rechaza_lo_raro():
    assert classify.parse_classification('```json\n{"es_pedido": true, "resumen": "Cocina Rosario"}\n```') == \
        {"es_pedido": True, "resumen": "Cocina Rosario"}
    assert classify.parse_classification('{"es_pedido": "si"}') is None      # no es booleano
    assert classify.parse_classification("no sé") is None
    assert classify.parse_classification('["es_pedido"]') is None
    assert len(classify.parse_classification('{"es_pedido": false, "resumen": "' + "x" * 999 + '"}')["resumen"]) == 200


def test_prompt_incluye_adjuntos_y_acota_el_cuerpo():
    msg = parse.parse_message(_raw(body="x" * 9000))
    p = classify.build_prompt(msg)
    assert "plano.pdf" in p and len(p) < 4500


def test_dedupe_y_tope():
    assert sync.pick_new_ids(["a", "b", "b", "c"], {"a"}) == ["b", "c"]
    assert sync.pick_new_ids([f"m{i}" for i in range(40)], set(), limit=5) == [f"m{i}" for i in range(5)]


@pytest.fixture
def conectado(db_session):
    async def _make():
        db_session.add(GmailConnection(
            id="default", email="x@y.com", connected_by="t",
            refresh_token_enc=oauth.encrypt_token("r", settings.SECRET_KEY)))
        await db_session.commit()
    return _make


@pytest.mark.asyncio
async def test_sync_guarda_pedidos_y_descartes_sin_repetir(client, db_session, conectado):
    await conectado()
    raws = {"m1": _raw("m1"), "m2": _raw("m2", subject="Oferta -50%", attach=False)}
    verdicts = {"m1": {"es_pedido": True, "resumen": "Cocina Laura"}, "m2": {"es_pedido": False, "resumen": ""}}

    async def clasificar(msg, model=None):
        return verdicts[msg["id"]]

    with patch.object(client_mod(), "access_token_from_refresh", AsyncMock(return_value="tok")), \
         patch.object(client_mod(), "list_message_ids", AsyncMock(return_value=["m1", "m2"])), \
         patch.object(client_mod(), "get_message", AsyncMock(side_effect=lambda t, mid: raws[mid])), \
         patch.object(classify, "classify_message", clasificar):
        r1 = (await client.post("/api/gmail/sync")).json()
        r2 = (await client.post("/api/gmail/sync")).json()
    assert r1["revisados"] == 2 and r1["pedidos_nuevos"] == 1
    assert r2["revisados"] == 0                      # no se reclasifica lo ya visto
    lista = (await client.get("/api/gmail/requests")).json()
    assert [m["id"] for m in lista] == ["m1"]
    assert lista[0]["attachments"] == [{"filename": "plano.pdf", "mime": "application/pdf", "size": 12345}]
    assert "attachment_id" not in str(lista) and "body" not in lista[0]
    assert len((await db_session.execute(select(GmailMessage))).scalars().all()) == 2


def client_mod():
    from app.modules.gmail import client as c
    return c


@pytest.mark.asyncio
async def test_si_la_ia_no_contesta_no_se_guarda_y_se_reintenta(client, db_session, conectado):
    await conectado()
    with patch.object(client_mod(), "access_token_from_refresh", AsyncMock(return_value="tok")), \
         patch.object(client_mod(), "list_message_ids", AsyncMock(return_value=["m1"])), \
         patch.object(client_mod(), "get_message", AsyncMock(return_value=_raw("m1"))), \
         patch.object(classify, "classify_message", AsyncMock(return_value=None)):
        r = (await client.post("/api/gmail/sync")).json()
    assert r["sin_clasificar"] == 1 and r["revisados"] == 0
    assert (await db_session.execute(select(GmailMessage))).first() is None


@pytest.mark.asyncio
async def test_sync_sin_conexion_o_con_permiso_vencido(client, conectado):
    assert (await client.post("/api/gmail/sync")).status_code == 409
    await conectado()
    with patch.object(client_mod(), "access_token_from_refresh", AsyncMock(side_effect=client_mod().ReconnectNeeded())):
        r = await client.post("/api/gmail/sync")
    assert r.status_code == 409 and r.json()["detail"] == "reconectar"


@pytest.mark.asyncio
async def test_descartar_saca_el_pedido_de_la_bandeja(client, db_session):
    db_session.add(GmailMessage(id="m9", subject="Cocina", es_pedido=True, status="nuevo"))
    await db_session.commit()
    assert len((await client.get("/api/gmail/requests")).json()) == 1
    assert (await client.post("/api/gmail/requests/m9/dismiss")).json() == {"ok": True}
    assert (await client.get("/api/gmail/requests")).json() == []
    assert (await client.post("/api/gmail/requests/nada/dismiss")).status_code == 404


@pytest.mark.asyncio
async def test_endpoints_requieren_sesion(client_no_auth):
    for method, path in (("post", "/api/gmail/sync"), ("get", "/api/gmail/requests"),
                         ("post", "/api/gmail/requests/x/dismiss")):
        assert (await getattr(client_no_auth, method)(path)).status_code == 401


@pytest.mark.asyncio
async def test_reviewed_lista_descartados_con_veredicto(client, db_session):
    from app.models.gmail_message import GmailMessage
    db_session.add(GmailMessage(id="m-no", subject="Promo", es_pedido=False, status="descartado"))
    db_session.add(GmailMessage(id="m-si", subject="Pedido presupuesto", es_pedido=True, status="nuevo"))
    await db_session.commit()
    r = await client.get("/api/gmail/reviewed")
    assert r.status_code == 200
    by_id = {m["id"]: m for m in r.json()}
    assert by_id["m-no"]["es_pedido"] is False and by_id["m-si"]["es_pedido"] is True


def _patch_gmail(raw, attach_bytes=b"%PDF-1.4 plano"):
    return (
        patch.object(client_mod(), "access_token_from_refresh", AsyncMock(return_value="tok")),
        patch.object(client_mod(), "get_message", AsyncMock(return_value=raw)),
        patch.object(client_mod(), "get_attachment", AsyncMock(return_value=attach_bytes)),
    )


async def _pedido(db_session):
    db_session.add(GmailMessage(id="m1", subject="Presupuesto cocina", es_pedido=True, status="nuevo"))
    await db_session.commit()


@pytest.mark.asyncio
async def test_brief_trae_texto_del_mail_y_adjuntos_aptos(client, db_session, conectado):
    await conectado()
    await _pedido(db_session)
    raw = _raw()
    raw["payload"]["parts"].append({"mimeType": "application/zip", "filename": "x.zip",
                                    "body": {"attachmentId": "att2", "size": 10}})
    raw["payload"]["parts"].append({"mimeType": "image/png", "filename": "gigante.png",
                                    "body": {"attachmentId": "att3", "size": 50 * 1024 * 1024}})
    p1, p2, p3 = _patch_gmail(raw)
    with p1, p2, p3:
        r = await client.get("/api/gmail/requests/m1/brief")
    assert r.status_code == 200
    j = r.json()
    assert "2,40 x 0,60" in j["brief_text"] and "Laura Gómez" in j["brief_text"]
    # solo el PDF: el zip no es plano y la imagen supera 10 MB
    assert [a["filename"] for a in j["attachments"]] == ["plano.pdf"]


@pytest.mark.asyncio
async def test_adjunto_se_baja_por_posicion_y_rechaza_los_no_aptos(client, db_session, conectado):
    await conectado()
    await _pedido(db_session)
    raw = _raw()
    raw["payload"]["parts"].append({"mimeType": "application/zip", "filename": "x.zip",
                                    "body": {"attachmentId": "att2", "size": 10}})
    p1, p2, p3 = _patch_gmail(raw)
    with p1, p2, p3:
        ok = await client.get("/api/gmail/requests/m1/attachments/0")
        zip_ = await client.get("/api/gmail/requests/m1/attachments/1")
        fuera = await client.get("/api/gmail/requests/m1/attachments/9")
    assert ok.status_code == 200 and ok.content == b"%PDF-1.4 plano"
    assert ok.headers["content-type"].startswith("application/pdf")
    assert zip_.status_code == 404 and fuera.status_code == 404


@pytest.mark.asyncio
async def test_no_pedido_no_se_expone(client, db_session, conectado):
    await conectado()
    db_session.add(GmailMessage(id="m9", subject="Promo", es_pedido=False, status="descartado"))
    await db_session.commit()
    assert (await client.get("/api/gmail/requests/m9/brief")).status_code == 404


@pytest.mark.asyncio
async def test_vincular_presupuesto_saca_el_pedido_de_la_bandeja(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    await _pedido(db_session)
    db_session.add(Quote(id="q-123", client_name="X", project="Y", messages=[], status=QuoteStatus.DRAFT))
    await db_session.commit()
    r = await client.post("/api/gmail/requests/m1/quote", json={"quote_id": "q-123"})
    assert r.status_code == 200
    m = (await db_session.execute(select(GmailMessage).where(GmailMessage.id == "m1"))).scalar_one()
    await db_session.refresh(m)
    assert (m.status, m.quote_id) == ("presupuesto", "q-123")
    assert (await client.get("/api/gmail/requests")).json() == []


@pytest.mark.asyncio
async def test_sync_clasifica_en_paralelo_con_tope_y_guarda_todo(client, db_session, conectado):
    import asyncio
    await conectado()
    ids = [f"p{i}" for i in range(12)]
    activos = {"now": 0, "max": 0}

    async def lenta(msg):
        activos["now"] += 1
        activos["max"] = max(activos["max"], activos["now"])
        await asyncio.sleep(0.02)
        activos["now"] -= 1
        return {"es_pedido": False, "resumen": "no"}

    with patch.object(client_mod(), "access_token_from_refresh", AsyncMock(return_value="tok")), \
         patch.object(client_mod(), "list_message_ids", AsyncMock(return_value=ids)), \
         patch.object(client_mod(), "get_message", AsyncMock(side_effect=lambda t, mid: _raw(mid))), \
         patch.object(classify, "classify_message", side_effect=lenta):
        r = await client.post("/api/gmail/sync")
    assert r.json()["revisados"] == 12
    assert 1 < activos["max"] <= sync.CONCURRENCY
    guardados = (await db_session.execute(select(GmailMessage.id))).scalars().all()
    assert sorted(guardados) == sorted(ids)


@pytest.mark.asyncio
async def test_pedido_cuyo_presupuesto_ya_no_existe_vuelve_a_la_bandeja(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    db_session.add(Quote(id="q-vivo", client_name="X", project="Y", messages=[], status=QuoteStatus.DRAFT))
    db_session.add(GmailMessage(id="huerfano", subject="A", es_pedido=True, status="presupuesto", quote_id="q-borrado"))
    db_session.add(GmailMessage(id="convertido", subject="B", es_pedido=True, status="presupuesto", quote_id="q-vivo"))
    await db_session.commit()
    ids = [m["id"] for m in (await client.get("/api/gmail/requests")).json()]
    assert ids == ["huerfano"]                       # el que tiene presupuesto vivo sigue fuera
    m = (await db_session.execute(select(GmailMessage).where(GmailMessage.id == "huerfano"))).scalar_one()
    await db_session.refresh(m)
    assert (m.status, m.quote_id) == ("nuevo", None)
