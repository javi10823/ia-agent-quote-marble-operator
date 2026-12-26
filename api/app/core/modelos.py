"""Qué se le puede mandar a cada modelo y cómo se lee su respuesta.

Los modelos hasta 4.6 aceptan temperature=0 y no razonan si no se les pide. Los posteriores
rechazan `temperature` (error 400) y pueden razonar antes de responder: el razonamiento gasta
`max_tokens` y tiempo, y la respuesta puede empezar con bloques que no son texto.

Para los modelos de hasta 4.6 el pedido no cambia.
"""
from __future__ import annotations

import re

# Piso de salida y de espera para los modelos que razonan. La espera es la que ya usa el
# armado de piezas; son topes técnicos, no ajustes del negocio.
MAX_TOKENS_CON_RAZONAMIENTO = 16000
ESPERA_CON_RAZONAMIENTO_S = 60.0


def acepta_temperatura(model: str) -> bool:
    """True solo para los modelos conocidos hasta 4.6. Ante la duda, False: omitir
    `temperature` nunca da error; mandarla sí."""
    if re.search(r"claude-3-", model or ""):
        return True
    m = re.search(r"claude-(?:opus|sonnet|haiku)-(\d+)(?:-(\d{1,2})(?!\d))?", model or "")
    return bool(m) and (int(m.group(1)), int(m.group(2) or 0)) <= (4, 6)


def params_de_llamada(model: str, max_tokens: int, temperatura_cero: bool = True) -> dict:
    """`model`, `max_tokens` y, si corresponde, `temperature` para `messages.create`.
    `temperatura_cero=False` para las llamadas que nunca la mandaron."""
    if not acepta_temperatura(model):
        return {"model": model, "max_tokens": max(max_tokens, MAX_TOKENS_CON_RAZONAMIENTO)}
    params = {"model": model, "max_tokens": max_tokens}
    if temperatura_cero:
        params["temperature"] = 0
    return params


def espera_de(model: str, segundos: float) -> float:
    """Tiempo de espera de una llamada: el de siempre, con un piso para los que razonan."""
    return segundos if acepta_temperatura(model) else max(segundos, ESPERA_CON_RAZONAMIENTO_S)


def texto_de(response) -> str:
    """El texto de la respuesta, sin los bloques de razonamiento ni de herramientas.
    El SDK instalado arma los bloques `thinking` como texto con `text=None`."""
    return "".join(
        b.text for b in response.content or []
        if isinstance(getattr(b, "text", None), str)
        and getattr(b, "type", None) not in ("thinking", "redacted_thinking")
    )
