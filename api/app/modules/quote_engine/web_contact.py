"""Teléfono y email del cliente del chatbot, sacados de lo que escribió en la conversación.

El bot los pide al arrancar ("¿me pasás nombre, WhatsApp y email?") pero el POST /api/v1/quote
no los traía como campos, así que el presupuesto quedaba sin contacto aunque el cliente los hubiera
dado. Acá se leen solo de los mensajes del CLIENTE (role "user"), con reglas fijas: sin IA.
"""
from __future__ import annotations

import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")


def contact_from_conversation(conversation: list[dict] | None) -> tuple[str | None, str | None]:
    """(teléfono, email) del primer dato válido que escribió el cliente; None si no hay."""
    phone: str | None = None
    email: str | None = None
    for msg in conversation or []:
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        text = msg.get("content")
        if not isinstance(text, str):
            continue
        if email is None:
            m = _EMAIL.search(text)
            if m:
                email = m.group(0).lower()
        if phone is None:
            for m in _PHONE.finditer(_EMAIL.sub(" ", text)):
                digits = re.sub(r"\D", "", m.group(0))
                if 8 <= len(digits) <= 15:
                    phone = re.sub(r"\s+", " ", m.group(0)).strip()
                    break
    return phone, email
