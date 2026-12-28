"""Qué datos del pedido sobreviven a un cálculo.

Un cálculo (`calculate_quote`) devuelve un breakdown nuevo con totales, MO, piezas, merma, etc. Pero el Paso 2 guardó en el
mismo breakdown datos que NO son resultado del cálculo (el ambiente del presupuesto, el plazo, el zócalo, el tipo de obra…).
Si el cálculo los pisa, `GET /pedido` pierde la vista por ambiente. La lista de claves que se conservan sale de la config
(`contexto_por_ambiente.claves_que_sobreviven_al_calculo`); lo que el cálculo sí produce se sigue reemplazando.
"""
import copy

from app.modules.quote_engine.context_requirements import contexto_por_ambiente_config


def claves_que_sobreviven() -> tuple[str, ...]:
    raw = contexto_por_ambiente_config().get("claves_que_sobreviven_al_calculo") or ()
    return tuple(str(k) for k in raw if isinstance(k, str) and k)


def preservar_claves_pedido(nuevo_bd: dict, viejo_bd: dict | None) -> dict:
    """Mezcla en `nuevo_bd` (resultado del cálculo) las claves del pedido que tenía `viejo_bd`. Muta y devuelve `nuevo_bd`.

    Si el cálculo ya trae la clave, manda el cálculo. Excepción: el plazo. `bd.plazo` es lo que eligió el operador en el
    Paso 2 (manda sobre el brief y el modelo, ver «Guard 1g» del agente): `delivery_days`, que es lo que lee el PDF, se
    alinea con él. Así el PDF y la pantalla nunca muestran dos plazos distintos."""
    if not isinstance(viejo_bd, dict) or not isinstance(nuevo_bd, dict):
        return nuevo_bd
    # Los avisos sobre el plano no son resultado del cálculo: sobreviven siempre.
    for k in (*claves_que_sobreviven(), "plano_sin_leer", "plano_reemplazado"):
        if k in viejo_bd and k not in nuevo_bd:
            nuevo_bd[k] = copy.deepcopy(viejo_bd[k])
    plazo = str(nuevo_bd.get("plazo") or "").strip()
    if plazo and "delivery_days" in nuevo_bd:
        nuevo_bd["delivery_days"] = plazo
    return nuevo_bd
