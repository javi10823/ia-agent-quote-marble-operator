"""Conectar la casilla de Gmail donde llegan los pedidos de presupuesto."""
import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.gmail_connection import GmailConnection
from app.models.gmail_message import GmailMessage
from app.modules.gmail import client as gmail_client, oauth, parse, sync

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/gmail", tags=["gmail"])

CONNECTION_ID = "default"

# Mismos límites que la subida de planos del operador.
PLAN_MIMES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
MAX_PLAN_BYTES = 10 * 1024 * 1024
MAX_PLAN_FILES = 5


def _configured() -> bool:
    return oauth.is_configured(
        settings.GOOGLE_OAUTH_CLIENT_ID, settings.GOOGLE_OAUTH_CLIENT_SECRET,
        settings.GOOGLE_OAUTH_REDIRECT_URI,
    )


def _frontend_url() -> str:
    if settings.FRONTEND_URL:
        return settings.FRONTEND_URL.rstrip("/")
    return (settings.CORS_ORIGINS[0] if settings.CORS_ORIGINS else "").rstrip("/")


def _back(result: str) -> RedirectResponse:
    return RedirectResponse(f"{_frontend_url()}/?" + urlencode({"gmail": result}), status_code=302)


@router.get("/status")
async def status(db: AsyncSession = Depends(get_db)):
    conn = await db.get(GmailConnection, CONNECTION_ID)
    return {
        "configured": _configured(),
        "connected": conn is not None,
        "email": conn.email if conn else None,
    }


@router.get("/connect")
async def connect(request: Request):
    """Devuelve la URL de Google a la que el navegador tiene que ir."""
    if not _configured():
        raise HTTPException(status_code=503, detail="Gmail todavía no está configurado en el servidor")
    state = oauth.sign_state(getattr(request.state, "user_email", "operator"), settings.SECRET_KEY)
    return {"url": oauth.build_auth_url(
        settings.GOOGLE_OAUTH_CLIENT_ID, settings.GOOGLE_OAUTH_REDIRECT_URI, state,
    )}


@router.get("/callback")
async def callback(
    code: str | None = None, state: str | None = None, error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Ruta pública (la abre Google): la protege el state firmado."""
    if error or not code:
        return _back("cancelado")
    username = oauth.verify_state(state or "", settings.SECRET_KEY)
    if not username or not _configured():
        return _back("error")
    try:
        tokens = await oauth.exchange_code(
            code, settings.GOOGLE_OAUTH_CLIENT_ID, settings.GOOGLE_OAUTH_CLIENT_SECRET,
            settings.GOOGLE_OAUTH_REDIRECT_URI,
        )
        refresh = tokens.get("refresh_token")
        if not refresh or not oauth.has_required_scopes(tokens.get("scope", "")):
            return _back("permisos")
        email = await oauth.fetch_profile_email(tokens["access_token"])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[gmail] conexión falló ({type(e).__name__})")  # sin tokens en el log
        return _back("error")
    conn = await db.get(GmailConnection, CONNECTION_ID)
    enc = oauth.encrypt_token(refresh, settings.SECRET_KEY)
    if conn:
        conn.email, conn.connected_by, conn.refresh_token_enc = email, username, enc
        conn.scopes = tokens.get("scope", "")
    else:
        db.add(GmailConnection(
            id=CONNECTION_ID, email=email, connected_by=username,
            refresh_token_enc=enc, scopes=tokens.get("scope", ""),
        ))
    await db.commit()
    return _back("conectado")


@router.post("/disconnect")
async def disconnect(db: AsyncSession = Depends(get_db)):
    conn = await db.get(GmailConnection, CONNECTION_ID)
    if conn:
        token = oauth.decrypt_token(conn.refresh_token_enc, settings.SECRET_KEY)
        if token:
            await oauth.revoke_token(token)
        await db.delete(conn)
        await db.commit()
    return {"connected": False}


def _serialize(m: GmailMessage) -> dict:
    return {
        "id": m.id, "from_name": m.from_name, "from_email": m.from_email, "subject": m.subject,
        "received_at": m.received_at.isoformat() if m.received_at else None,
        "resumen": m.resumen, "snippet": m.snippet,
        "attachments": m.attachments or [], "status": m.status, "quote_id": m.quote_id,
    }


@router.post("/sync")
async def sync_now(db: AsyncSession = Depends(get_db)):
    """Revisa la casilla: clasifica los mails nuevos y deja en la bandeja los pedidos."""
    conn = await db.get(GmailConnection, CONNECTION_ID)
    if not conn:
        raise HTTPException(status_code=409, detail="Gmail no está conectado")
    refresh = oauth.decrypt_token(conn.refresh_token_enc, settings.SECRET_KEY)
    if not refresh:
        raise HTTPException(status_code=409, detail="reconectar")
    try:
        access = await gmail_client.access_token_from_refresh(
            refresh, settings.GOOGLE_OAUTH_CLIENT_ID, settings.GOOGLE_OAUTH_CLIENT_SECRET,
        )
        return await sync.sync_inbox(db, access)
    except gmail_client.ReconnectNeeded:
        raise HTTPException(status_code=409, detail="reconectar")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[gmail] sync falló ({type(e).__name__})")
        raise HTTPException(status_code=502, detail="No se pudo leer Gmail. Probá de nuevo.")


@router.get("/requests")
async def list_requests(db: AsyncSession = Depends(get_db)):
    from app.models.quote import Quote

    rows = (await db.execute(
        select(GmailMessage).where(GmailMessage.es_pedido.is_(True), GmailMessage.status == "nuevo")
        .order_by(GmailMessage.received_at.desc()).limit(50)
    )).scalars().all()
    # Un pedido ya convertido en presupuesto cuyo presupuesto se borró vuelve a la bandeja
    # (los borrados anteriores a que el borrado los reabriera los dejaban huérfanos).
    convertidos = (await db.execute(
        select(GmailMessage).where(
            GmailMessage.es_pedido.is_(True),
            GmailMessage.status == "presupuesto",
            GmailMessage.quote_id.is_not(None),
        ).order_by(GmailMessage.received_at.desc()).limit(50)
    )).scalars().all()
    if convertidos:
        existentes = set((await db.execute(
            select(Quote.id).where(Quote.id.in_([m.quote_id for m in convertidos]))
        )).scalars().all())
        for m in convertidos:
            if m.quote_id not in existentes:
                m.status, m.quote_id = "nuevo", None
                rows.append(m)
        await db.commit()
    return [_serialize(m) for m in sorted(rows, key=lambda m: m.received_at or 0, reverse=True)]


@router.get("/reviewed")
async def list_reviewed(db: AsyncSession = Depends(get_db)):
    """Todo lo revisado (pedidos y no pedidos) con el veredicto de la IA, para auditar el clasificador."""
    rows = (await db.execute(
        select(GmailMessage).order_by(GmailMessage.received_at.desc()).limit(100)
    )).scalars().all()
    return [{**_serialize(m), "es_pedido": m.es_pedido} for m in rows]


@router.post("/requests/{message_id}/dismiss")
async def dismiss_request(message_id: str, db: AsyncSession = Depends(get_db)):
    m = await db.get(GmailMessage, message_id)
    if not m:
        raise HTTPException(status_code=404, detail="No existe")
    m.status = "descartado"
    await db.commit()
    return {"ok": True}


async def _access_token(db: AsyncSession) -> str:
    conn = await db.get(GmailConnection, CONNECTION_ID)
    if not conn:
        raise HTTPException(status_code=409, detail="Gmail no está conectado")
    refresh = oauth.decrypt_token(conn.refresh_token_enc, settings.SECRET_KEY)
    if not refresh:
        raise HTTPException(status_code=409, detail="reconectar")
    try:
        return await gmail_client.access_token_from_refresh(
            refresh, settings.GOOGLE_OAUTH_CLIENT_ID, settings.GOOGLE_OAUTH_CLIENT_SECRET,
        )
    except gmail_client.ReconnectNeeded:
        raise HTTPException(status_code=409, detail="reconectar")


def usable_attachments(attachments: list[dict]) -> list[dict]:
    """Adjuntos que el flujo de planos acepta (PDF/imagen, <=10 MB), con su posición en el mail."""
    out = []
    for i, a in enumerate(attachments):
        if a.get("mime") in PLAN_MIMES and 0 < int(a.get("size") or 0) <= MAX_PLAN_BYTES:
            out.append({"index": i, "filename": a["filename"], "mime": a["mime"], "size": a["size"]})
    return out[:MAX_PLAN_FILES]


def build_brief(parsed: dict) -> str:
    """Texto que se le pasa a la IA como brief: el mail tal cual, sin interpretarlo."""
    head = f"Pedido recibido por mail de {parsed['from_name'] or parsed['from_email']}"
    if parsed["subject"]:
        head += f" (asunto: {parsed['subject']})"
    return f"{head}.\n\n{parsed['body'] or parsed['snippet']}".strip()


async def _load_request(db: AsyncSession, message_id: str) -> tuple[GmailMessage, dict, str]:
    m = await db.get(GmailMessage, message_id)
    if not m or not m.es_pedido:
        raise HTTPException(status_code=404, detail="No existe ese pedido")
    access = await _access_token(db)
    try:
        parsed = parse.parse_message(await gmail_client.get_message(access, message_id))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[gmail] no se pudo leer el mail ({type(e).__name__})")
        raise HTTPException(status_code=502, detail="No se pudo leer el mail. Probá de nuevo.")
    return m, parsed, access


@router.get("/requests/{message_id}/brief")
async def request_brief(message_id: str, db: AsyncSession = Depends(get_db)):
    """Texto del mail y adjuntos aptos para armar el presupuesto."""
    _m, parsed, _access = await _load_request(db, message_id)
    return {
        "brief_text": build_brief(parsed),
        "attachments": usable_attachments(parsed["attachments"]),
    }


@router.get("/requests/{message_id}/attachments/{index}")
async def request_attachment(message_id: str, index: int, db: AsyncSession = Depends(get_db)):
    _m, parsed, access = await _load_request(db, message_id)
    allowed = {a["index"] for a in usable_attachments(parsed["attachments"])}
    if index not in allowed:
        raise HTTPException(status_code=404, detail="Adjunto no disponible")
    att = parsed["attachments"][index]
    try:
        data = await gmail_client.get_attachment(access, message_id, att["attachment_id"])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[gmail] no se pudo bajar el adjunto ({type(e).__name__})")
        raise HTTPException(status_code=502, detail="No se pudo bajar el adjunto. Probá de nuevo.")
    return Response(content=data, media_type=att["mime"])


class LinkQuote(BaseModel):
    quote_id: str


@router.post("/requests/{message_id}/quote")
async def link_quote(message_id: str, body: LinkQuote, db: AsyncSession = Depends(get_db)):
    """Marca el pedido como ya convertido en presupuesto (sale de la bandeja)."""
    m = await db.get(GmailMessage, message_id)
    if not m:
        raise HTTPException(status_code=404, detail="No existe")
    m.status = "presupuesto"
    m.quote_id = body.quote_id
    await db.commit()
    return {"ok": True}
