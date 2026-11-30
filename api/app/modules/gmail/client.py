"""Llamadas a la API de Gmail (solo lectura). Los tests reemplazan estas funciones."""
from __future__ import annotations

import httpx

API = "https://gmail.googleapis.com/gmail/v1/users/me"
TOKEN_URL = "https://oauth2.googleapis.com/token"
# Bandeja de entrada, últimos 30 días, sin promociones/redes/foros.
INBOX_QUERY = "in:inbox newer_than:30d -category:promotions -category:social -category:forums"


class ReconnectNeeded(Exception):
    """El permiso fue revocado o venció (la app de Google en modo prueba vence a los 7 días)."""


async def access_token_from_refresh(refresh_token: str, client_id: str, client_secret: str) -> str:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(TOKEN_URL, data={
            "refresh_token": refresh_token, "client_id": client_id,
            "client_secret": client_secret, "grant_type": "refresh_token",
        })
    if r.status_code in (400, 401):
        raise ReconnectNeeded()
    r.raise_for_status()
    return r.json()["access_token"]


async def list_message_ids(access_token: str, max_results: int = 50) -> list[str]:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(
            f"{API}/messages", params={"q": INBOX_QUERY, "maxResults": max_results},
            headers={"Authorization": f"Bearer {access_token}"},
        )
    r.raise_for_status()
    return [m["id"] for m in r.json().get("messages") or []]


async def get_message(access_token: str, message_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(
            f"{API}/messages/{message_id}", params={"format": "full"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
    r.raise_for_status()
    return r.json()


async def get_attachment(access_token: str, message_id: str, attachment_id: str) -> bytes:
    import base64
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.get(
            f"{API}/messages/{message_id}/attachments/{attachment_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
    r.raise_for_status()
    data = r.json().get("data") or ""
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
