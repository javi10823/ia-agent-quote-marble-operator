"""Que una lectura de plano fallida o cortada nunca pase callada.

Cuando un lector falla, el que sigue es de respaldo: sus medidas salen marcadas
DUDOSO y el despiece muestra un aviso. Funciones puras: sin DB ni LLM.
"""
from __future__ import annotations

# Clave del breakdown: el plano no se pudo leer y no quedó despiece del lector.
CLAVE_FALLIDA = "lectura_fallida"
# Clave del despiece: qué falló durante la lectura que se está mostrando.
CLAVE_AVISOS = "avisos_lectura"
CORTADA = "respuesta_cortada"

MOTIVO_RESPALDO = "Falló una lectura del plano: esta medida es de respaldo, verificala"


def cortada(response) -> bool:
    """El modelo se quedó sin tokens: la respuesta está incompleta."""
    return getattr(response, "stop_reason", None) == "max_tokens"


def motivo_llano(error) -> str:
    """El error técnico de un lector, en castellano para el operador."""
    t = str(error or "").lower()
    if CORTADA in t:
        return "la respuesta llegó cortada"
    if "local_cotas" in t or "bbox_too_small" in t:
        return "no encontré cotas junto a la mesada"
    if "timeout" in t or "timed out" in t:
        return "tardó demasiado"
    if "json" in t or "parse" in t:
        return "la respuesta no se pudo entender"
    return "el servicio de lectura dio un error"


def avisar(result: dict, texto: str) -> None:
    avisos = result.setdefault(CLAVE_AVISOS, [])
    if texto not in avisos:
        avisos.append(texto)


def marcar_dudoso(result: dict, motivo: str = MOTIVO_RESPALDO) -> dict:
    """Marca DUDOSO todas las medidas. No pisa CONFLICTO ni UNANCHORED (dicen más).

    `por_respaldo` distingue esta marca de la duda propia del lector: el valor se
    sigue usando para no volver a preguntar datos que el plano ya dice."""
    def _marcar(campo):
        if isinstance(campo, dict) and campo.get("status") not in ("CONFLICTO", "UNANCHORED", "DUDOSO"):
            campo.update(status="DUDOSO", motivo=motivo, por_respaldo=True)

    for sector in result.get("sectores") or []:
        for tramo in sector.get("tramos") or []:
            for clave in ("largo_m", "ancho_m", "m2"):
                _marcar(tramo.get(clave))
            for zocalo in tramo.get("zocalos") or []:
                _marcar(zocalo)
    result["requires_human_review"] = True
    return result


def sin_medida_firme(campo: dict) -> bool:
    """True si la medida no sirve como dato del plano (no anclada o el lector dudó)."""
    status = campo.get("status")
    return status == "UNANCHORED" or (status == "DUDOSO" and not campo.get("por_respaldo"))
