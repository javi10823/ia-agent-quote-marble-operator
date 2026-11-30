"""Borrar un presupuesto del sistema sin tocar Drive (?keep_drive=true)."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus


async def _quote(db_session, qid="q-del-1", drive_id="drive-file-123"):
    db_session.add(Quote(
        id=qid, client_name="Cliente", project="Obra", messages=[],
        status=QuoteStatus.VALIDATED, drive_file_id=drive_id,
    ))
    await db_session.commit()


async def _existe(db_session, qid):
    return (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_keep_drive_borra_del_sistema_y_no_toca_drive(client, db_session):
    await _quote(db_session)
    with patch("app.modules.agent.tools.drive_tool.delete_drive_file", new=AsyncMock(return_value=True)) as drive:
        r = await client.delete("/api/quotes/q-del-1?keep_drive=true")
    assert r.status_code == 200 and r.json()["deleted"] == ["q-del-1"]
    drive.assert_not_called()                                   # Drive intacto
    assert not await _existe(db_session, "q-del-1")             # pero ya no está en el sistema


@pytest.mark.asyncio
async def test_sin_la_opcion_el_comportamiento_de_siempre_borra_el_archivo_de_drive(client, db_session):
    await _quote(db_session, "q-del-2", "drive-file-999")
    with patch("app.modules.agent.tools.drive_tool.delete_drive_file", new=AsyncMock(return_value=True)) as drive:
        r = await client.delete("/api/quotes/q-del-2")
    assert r.status_code == 200
    drive.assert_awaited_once_with("drive-file-999")
    assert not await _existe(db_session, "q-del-2")


@pytest.mark.asyncio
async def test_el_pedido_de_gmail_vuelve_a_la_bandeja_al_borrar_su_presupuesto(client, db_session):
    from app.models.gmail_message import GmailMessage
    await _quote(db_session, "q-del-3", None)
    db_session.add(GmailMessage(id="m-1", subject="Pedido", es_pedido=True, status="presupuesto", quote_id="q-del-3"))
    await db_session.commit()
    r = await client.delete("/api/quotes/q-del-3?keep_drive=true")
    assert r.status_code == 200
    m = (await db_session.execute(select(GmailMessage).where(GmailMessage.id == "m-1"))).scalar_one()
    await db_session.refresh(m)
    assert (m.status, m.quote_id) == ("nuevo", None)
    assert [x["id"] for x in (await client.get("/api/gmail/requests")).json()] == ["m-1"]
