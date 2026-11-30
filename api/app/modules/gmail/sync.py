"""Revisar la casilla: trae los mails nuevos, la IA los clasifica, el código deduplica."""
from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gmail_message import GmailMessage
from app.modules.gmail import classify, client, parse

MAX_NEW_PER_SYNC = 25  # tope de costo: el resto se procesa en la próxima actualización
CONCURRENCY = 5  # mails que se leen y clasifican a la vez


def pick_new_ids(listed: list[str], known: set[str], limit: int = MAX_NEW_PER_SYNC) -> list[str]:
    """Ids que todavía no se revisaron, en el orden de Gmail (más nuevos primero), sin repetir."""
    seen, out = set(known), []
    for mid in listed:
        if mid in seen:
            continue
        seen.add(mid)
        out.append(mid)
        if len(out) >= limit:
            break
    return out


async def sync_inbox(db: AsyncSession, access_token: str) -> dict:
    listed = await client.list_message_ids(access_token)
    known = set((await db.execute(select(GmailMessage.id).where(GmailMessage.id.in_(listed)))).scalars()) if listed else set()
    new_ids = pick_new_ids(listed, known)
    nuevos = pedidos = sin_clasificar = 0
    sem = asyncio.Semaphore(CONCURRENCY)

    async def _one(mid: str):
        async with sem:
            msg = parse.parse_message(await client.get_message(access_token, mid))
            return msg, await classify.classify_message(msg)

    # Se leen y clasifican en paralelo; la base se escribe después, de a uno y en orden.
    results = await asyncio.gather(*(_one(mid) for mid in new_ids))
    for mid, (msg, verdict) in zip(new_ids, results):
        if verdict is None:
            sin_clasificar += 1  # no se guarda: se reintenta
            continue
        db.add(GmailMessage(
            id=mid, thread_id=msg["thread_id"], from_name=msg["from_name"],
            from_email=msg["from_email"], subject=msg["subject"],
            received_at=msg["received_at"], snippet=msg["snippet"],
            attachments=[{k: a[k] for k in ("filename", "mime", "size")} for a in msg["attachments"]],
            es_pedido=verdict["es_pedido"], resumen=verdict["resumen"],
            status="nuevo" if verdict["es_pedido"] else "descartado",
        ))
        nuevos += 1
        pedidos += verdict["es_pedido"]
    await db.commit()
    return {
        "revisados": nuevos, "pedidos_nuevos": pedidos, "sin_clasificar": sin_clasificar,
        "pendientes": max(0, len([i for i in listed if i not in known]) - len(new_ids)),
    }
