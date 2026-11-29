"""OAuth de Google para leer la casilla de pedidos (solo lectura).

Funciones puras (URL, state firmado, cifrado) + llamadas HTTP finas a Google que
los tests reemplazan. El código nunca recibe la contraseña de Gmail: Google
devuelve un permiso revocable (refresh token) que se guarda cifrado.
"""
from __future__ import annotations

import base64
import hashlib
import time
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from jose import JWTError, jwt

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
STATE_TTL_SECONDS = 600
_STATE_PURPOSE = "gmail_oauth"


def is_configured(client_id: str, client_secret: str, redirect_uri: str) -> bool:
    return bool(client_id and client_secret and redirect_uri)


def _fernet(secret_key: str) -> Fernet:
    digest = hashlib.sha256(f"gmail-token:{secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token(token: str, secret_key: str) -> str:
    return _fernet(secret_key).encrypt(token.encode()).decode()


def decrypt_token(blob: str, secret_key: str) -> str | None:
    try:
        return _fernet(secret_key).decrypt(blob.encode()).decode()
    except InvalidToken:
        return None


def sign_state(username: str, secret_key: str, now: float | None = None) -> str:
    """State anti-CSRF: liga el callback al operador que tocó "Conectar"."""
    iat = int(now if now is not None else time.time())
    return jwt.encode(
        {"sub": username, "purpose": _STATE_PURPOSE, "iat": iat, "exp": iat + STATE_TTL_SECONDS},
        secret_key, algorithm="HS256",
    )


def verify_state(state: str, secret_key: str) -> str | None:
    try:
        payload = jwt.decode(state, secret_key, algorithms=["HS256"])
    except JWTError:
        return None
    if payload.get("purpose") != _STATE_PURPOSE:
        return None
    return payload.get("sub")


def build_auth_url(client_id: str, redirect_uri: str, state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",  # para que Google siempre devuelva refresh token
        "state": state,
    })


def has_required_scopes(granted: str) -> bool:
    return set(SCOPES) <= set((granted or "").split())


async def exchange_code(code: str, client_id: str, client_secret: str, redirect_uri: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(TOKEN_URL, data={
            "code": code, "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code",
        })
    r.raise_for_status()
    return r.json()


async def fetch_profile_email(access_token: str) -> str:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(PROFILE_URL, headers={"Authorization": f"Bearer {access_token}"})
    r.raise_for_status()
    return r.json()["emailAddress"]


async def revoke_token(token: str) -> None:
    """Best effort: si Google no responde, igual se borra la conexión local."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(REVOKE_URL, data={"token": token})
    except httpx.HTTPError:
        pass
