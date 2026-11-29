"""Pasa un mensaje de la API de Gmail a un dict simple. Puro: sin red ni DB."""
from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from email.utils import parseaddr, parsedate_to_datetime

MAX_BODY_CHARS = 3000


def _header(payload: dict, name: str) -> str:
    for h in payload.get("headers") or []:
        if (h.get("name") or "").lower() == name.lower():
            return h.get("value") or ""
    return ""


def _b64(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


def _walk(part: dict):
    yield part
    for sub in part.get("parts") or []:
        yield from _walk(sub)


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _body_text(payload: dict) -> str:
    plain, html = [], []
    for part in _walk(payload):
        if part.get("filename"):
            continue
        data = (part.get("body") or {}).get("data")
        if not data:
            continue
        mime = part.get("mimeType") or ""
        if mime == "text/plain":
            plain.append(_b64(data))
        elif mime == "text/html":
            html.append(_strip_html(_b64(data)))
    text = "\n".join(plain) if plain else "\n".join(html)
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:MAX_BODY_CHARS]


def _attachments(payload: dict) -> list[dict]:
    out = []
    for part in _walk(payload):
        filename = part.get("filename") or ""
        body = part.get("body") or {}
        if filename and body.get("attachmentId"):
            out.append({
                "filename": filename[:200],
                "mime": part.get("mimeType") or "",
                "size": int(body.get("size") or 0),
                "attachment_id": body["attachmentId"],
            })
    return out


def parse_message(msg: dict) -> dict:
    payload = msg.get("payload") or {}
    name, email = parseaddr(_header(payload, "From"))
    received = None
    try:
        received = parsedate_to_datetime(_header(payload, "Date"))
        if received.tzinfo is None:
            received = received.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        ts = msg.get("internalDate")
        if ts:
            received = datetime.fromtimestamp(int(ts) / 1000, tz=timezone.utc)
    return {
        "id": msg.get("id") or "",
        "thread_id": msg.get("threadId") or "",
        "from_name": name[:200],
        "from_email": email[:320],
        "subject": _header(payload, "Subject")[:500],
        "received_at": received,
        "snippet": (msg.get("snippet") or "")[:500],
        "body": _body_text(payload),
        "attachments": _attachments(payload),
    }
