"""Endereza un plano sin texto (foto o escaneo) antes de leer sus cotas.

Caso real (03/12/2026): una foto de un plano a mano, girada 90°, se leyó con los números
dados vuelta: «62» como «29» y «261» como «162». Los modelos eligen bien cuál de varias
versiones está derecha, pero adivinan mal el ángulo de una sola: por eso se muestran las 4
orientaciones y se pide la que se lee derecha. El giro lo aplica el código.

Ante cualquier falla, o si el modelo no está seguro, se devuelve la imagen tal cual.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re

from app.core.modelos import espera_de, params_de_llamada, texto_de
from app.modules.quote_engine import lectura_fallas
from app.modules.usage.registro import registrar_uso

logger = logging.getLogger(__name__)

ORIENT_TIMEOUT_SECONDS = 25.0
THUMB_PX = 900
# Opción → grados para PIL `rotate` (sentido antihorario), en el orden en que se muestran.
ROTATIONS = {"A": 0, "B": 90, "C": 180, "D": 270}

_PROMPT = """Te muestro la MISMA imagen de un plano girada de 4 formas (A, B, C, D). ¿En cuál se leen los números y textos escritos derechos, de izquierda a derecha, sin estar dados vuelta ni de costado? Mirá sobre todo los números de las medidas. Respondé SOLO JSON: {"derecha": "A"|"B"|"C"|"D", "seguro": true|false}"""


def exif_upright(image_bytes: bytes) -> bytes:
    """Aplica la orientación EXIF de una foto de celular (la que el visor aplica y el modelo no)."""
    try:
        from PIL import Image, ImageOps

        img = Image.open(io.BytesIO(image_bytes))
        if img.getexif().get(0x0112, 1) in (None, 1):  # 0x0112 = Orientation; 1 = ya derecha
            return image_bytes
        fixed = ImageOps.exif_transpose(img)
        out = io.BytesIO()
        fixed.convert("RGB").save(out, format="JPEG", quality=92)
        return out.getvalue()
    except Exception:  # noqa: BLE001 — sin EXIF legible, la imagen sigue igual
        return image_bytes


def rotation_from_answer(data: dict | None) -> int:
    """Respuesta del modelo → grados a girar. 0 si no está seguro o la respuesta no sirve."""
    if not isinstance(data, dict) or data.get("seguro") is not True:
        return 0
    return ROTATIONS.get(str(data.get("derecha") or "").strip().upper(), 0)


def rotate_jpeg(image_bytes: bytes, degrees: int) -> bytes:
    """Gira la imagen (antihorario, como PIL) y la devuelve en JPEG. 0° → sin cambios."""
    if degrees % 360 == 0:
        return image_bytes
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    out = io.BytesIO()
    img.rotate(degrees, expand=True).save(out, format="JPEG", quality=92)
    return out.getvalue()


def _thumb_b64(img) -> str:
    im = img.copy()
    im.thumbnail((THUMB_PX, THUMB_PX))
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


async def upright(
    image_bytes: bytes, model: str | None = None, errores: list[str] | None = None,
) -> tuple[bytes, int]:
    """(imagen derecha, grados aplicados). Ante cualquier falla: (original, 0)."""
    response = None
    try:
        import anthropic
        from PIL import Image

        from app.core.config import settings

        img = Image.open(io.BytesIO(image_bytes))
        content: list[dict] = []
        for key, deg in ROTATIONS.items():
            content.append({"type": "text", "text": f"Imagen {key}:"})
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg",
                "data": _thumb_b64(img.rotate(deg, expand=True)),
            }})
        content.append({"type": "text", "text": _PROMPT})
        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        response = await asyncio.wait_for(
            client.messages.create(
                **params_de_llamada(model or settings.ANTHROPIC_MODEL, 100),
                messages=[{"role": "user", "content": content}],
            ),
            timeout=espera_de(model or settings.ANTHROPIC_MODEL, ORIENT_TIMEOUT_SECONDS),
        )
        await registrar_uso(None, model or settings.ANTHROPIC_MODEL, getattr(response, "usage", None), "lectura_plano")
        text = texto_de(response)
        m = re.search(r"\{.*\}", text, re.S)
        if lectura_fallas.cortada(response) and not m:
            raise ValueError(lectura_fallas.CORTADA)
        degrees = rotation_from_answer(json.loads(m.group(0)) if m else None)
        logger.info(f"[plan-orientation] respuesta={text.strip()[:80]!r} → giro {degrees}°")
        return rotate_jpeg(image_bytes, degrees), degrees
    except Exception as e:  # noqa: BLE001 — falla no fatal, se lee como vino
        logger.warning(f"[plan-orientation] no se pudo enderezar ({type(e).__name__}): {e}")
        if errores is not None:
            errores.append(lectura_fallas.CORTADA if lectura_fallas.cortada(response) else f"{type(e).__name__}: {e}")
        return image_bytes, 0
