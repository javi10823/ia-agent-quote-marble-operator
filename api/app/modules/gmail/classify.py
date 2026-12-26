"""¿Este mail es un pedido de presupuesto de marmolería? La IA razona; el código valida.

La IA solo contesta sí/no y un resumen de una línea. Código arma la lista, deduplica por
id de mensaje y nunca crea nada solo.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re

from app.core.modelos import espera_de, params_de_llamada, texto_de
from app.modules.usage.registro import registrar_uso

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30.0
MAX_RESUMEN = 200

_PROMPT = """Sos el filtro de la casilla de una marmolería (mesadas de cocina y baño en granito, mármol, silestone, dekton, etc.). Decidí si este mail es un PEDIDO DE PRESUPUESTO de un cliente, arquitecto o estudio (pide precio/cotización de mesadas, bachas, zócalos, trabajos en piedra; suele traer medidas, planos o fotos).

NO son pedidos: publicidad, newsletters, facturas y pagos de proveedores, notificaciones automáticas, avisos de seguridad, mails personales, respuestas a presupuestos ya enviados que no piden algo nuevo.

Devolvé SOLO JSON: {{"es_pedido": true|false, "resumen": "una línea: qué pide y para quién/dónde si se sabe"}}
Si dudás, es_pedido = false.

De: {de}
Asunto: {asunto}
Adjuntos: {adjuntos}
Texto:
{cuerpo}"""


def build_prompt(msg: dict) -> str:
    names = ", ".join(a["filename"] for a in msg.get("attachments") or []) or "ninguno"
    return _PROMPT.format(
        de=f"{msg.get('from_name', '')} <{msg.get('from_email', '')}>",
        asunto=msg.get("subject", ""),
        adjuntos=names,
        cuerpo=(msg.get("body") or msg.get("snippet") or "")[:3000],
    )


def parse_classification(text: str) -> dict | None:
    """Texto del modelo → {"es_pedido": bool, "resumen": str} o None si no se entiende
    (en ese caso el mail NO se guarda y se reintenta en la próxima actualización)."""
    text = re.sub(r"^```(?:json)?\s*", "", (text or "").strip())
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("es_pedido"), bool):
        return None
    return {"es_pedido": data["es_pedido"], "resumen": str(data.get("resumen") or "")[:MAX_RESUMEN]}


async def classify_message(msg: dict, model: str | None = None) -> dict | None:
    try:
        import anthropic
        from app.core.config import settings

        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        response = await asyncio.wait_for(
            client.messages.create(
                **params_de_llamada(model or settings.ANTHROPIC_MODEL, 300),
                messages=[{"role": "user", "content": build_prompt(msg)}],
            ),
            timeout=espera_de(model or settings.ANTHROPIC_MODEL, TIMEOUT_SECONDS),
        )
        await registrar_uso(None, model or settings.ANTHROPIC_MODEL, getattr(response, "usage", None), "gmail")
        return parse_classification(texto_de(response))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[gmail] clasificación falló ({type(e).__name__})")
        return None
