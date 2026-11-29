"""Conectar la casilla de Gmail donde llegan los pedidos de presupuesto."""
import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.gmail_connection import GmailConnection
from app.modules.gmail import oauth

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/gmail", tags=["gmail"])

CONNECTION_ID = "default"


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
