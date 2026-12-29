"""Cotas de un plano SIN texto (foto o PDF escaneado), transcriptas por visión.

La IA solo transcribe los números que están escritos en el plano y dónde; no
decide a qué pieza pertenecen (eso lo hace el lector multi-crop) ni calcula
nada. Código chequea después el resultado contra los m² impresos del plano.
Las funciones puras (parseo y chequeo de m²) no usan DB ni LLM.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re

from app.core.modelos import espera_de, params_de_llamada, texto_de
from app.modules.quote_engine.cotas_extractor import Cota

from app.modules.quote_engine import lectura_fallas
from app.modules.usage.registro import medir

logger = logging.getLogger(__name__)

TRANSCRIBE_TIMEOUT_SECONDS = 45.0
MIN_COTA_M = 0.05
MAX_COTA_M = 10.0
MAX_COTAS = 60
AREA_TOLERANCE_PCT = 5.0

_PROMPT = """Sos un transcriptor de números de planos de marmolería. NO interpretes ni calcules: solo copiá lo que está escrito. Mirá la imagen completa, incluidas las medidas escritas en vertical (giradas) y las pequeñas.

Devolvé SOLO JSON con este formato:
{"cotas": [{"texto": "1,36", "x": 0.31, "y": 0.18, "vertical": false}],
 "areas_m2": [{"texto": "1,53", "etiqueta": "Mesada 1"}],
 "notas": ["Pileta de apoyo", "Zócalo 7 cm"]}

- "cotas": cada medida lineal escrita sobre el dibujo, en metros (ej. 1,36 / 0,60 / 1,19 / 0,98). Incluí TODAS, también las que están giradas. "x" e "y" son la posición del centro del número como fracción 0-1 del ancho y del alto de la imagen (0,0 = arriba a la izquierda). "vertical": true si el número está escrito girado.
- "areas_m2": SOLO los números que traen la unidad m2 / m² (ej. "1,53 m2", "TOTAL 2,12 m2"). Un número con m2 va únicamente acá y NUNCA en "cotas".
- "notas": los textos escritos en el dibujo que hablan de pileta, anafe, zócalo, frentín, regrueso, corte a 45°, colocación o material (ej. "Pileta de apoyo", "Zócalo trasero 70 mm"). Copialos tal cual, con su medida, uno por ítem, máximo 20. Incluí SIEMPRE los que nombran zócalo, faldón/frentín o alzada (ej. \"Zócalo de granito 0,10\", \"Alzada\", \"Faldón\"). Si no hay, lista vacía.
- Si una medida está en cm o mm, convertila a metros solo si la unidad está escrita.
- NO incluyas teléfonos, fechas, escalas (1:50), números de plano ni medidas de artefactos (pileta, anafe) como cotas de mesada.
- Si no estás seguro de un dígito, no incluyas ese número. Mejor omitir que inventar."""


# El número tal como viene escrito. Sin el cero adelante (".55") solo si el texto
# empieza así: en "Esp.20" el punto es de la abreviatura.
_NUMERO = re.compile(r"^\s*[.,]\d+|\d+(?:[.,]\d+)?")
# Una cota: el número solo, con la unidad como mucho. Lo demás ("45°", "Curve 77")
# no se convierte nunca.
_COTA = re.compile(r"\s*(\d*[.,]\d+|\d+)\s*(mm|cm|m)?\.?\s*", re.IGNORECASE)


def _num(raw) -> float | None:
    if isinstance(raw, (int, float)):
        return float(raw)
    m = _NUMERO.search(str(raw or ""))
    return float(m.group(0).strip().replace(",", ".")) if m else None


def _es_entero_sin_unidad(raw) -> bool:
    m = _COTA.fullmatch(str(raw or ""))
    return bool(m) and not m.group(2) and m.group(1).isdigit()


def _divisor_de_enteros(textos: list) -> float | None:
    """En qué unidad está un plano que escribe las medidas sin unidad y sin coma:
    100 (centímetros), 1000 (milímetros) o None si no se puede asegurar. Con None
    los enteros quedan como vinieron y los de más de 10 se descartan: es mejor una
    medida en blanco que una mal convertida.

    Se decide mirando el plano entero, y solo si esos enteros son mayoría. Si además
    hay medidas que parecen metros ("0,60"), la lectura vino mezclada: no se toca."""
    for t in textos:
        m = _COTA.fullmatch(str(t or ""))
        if m and not m.group(2) and not m.group(1).isdigit() and _num(t) < 5:
            return None
    enteros = [_num(t) for t in textos if _es_entero_sin_unidad(t)]
    enteros = [v for v in enteros if v > MAX_COTA_M]
    if len(enteros) < 2 or len(enteros) * 2 <= len(textos):
        return None
    # En cm siempre aparece algún fondo o retiro de 30 a 120; en mm esos valores van de 300 para arriba.
    chicas = {v for v in enteros if 30 <= v <= 120}
    if chicas and max(enteros) < 600:
        # En un mueble chico en mm lo único "chico" es el zócalo y las piezas pasan de 300:
        # para asegurar cm tiene que haber más medidas chicas distintas que grandes.
        return 100.0 if len(chicas) > sum(v >= 300 for v in enteros) else None
    if not chicas and max(enteros) >= 1000 and min(enteros) >= 100:
        return 1000.0
    return None


def _medida_en_metros(raw, divisor: float | None) -> float | None:
    value = _num(raw)
    m = _COTA.fullmatch(str(raw or ""))
    if value is None or not m:
        return value
    numero, unidad = m.group(1), (m.group(2) or "").lower()
    if unidad in ("mm", "cm"):
        # "1,50 cm" es un valor en metros con la unidad mal puesta.
        if not numero.isdigit() and value < 5:
            return value
        return value / (1000.0 if unidad == "mm" else 100.0)
    if divisor and not unidad and numero.isdigit():
        return value / divisor
    return value


def parse_transcription(data: dict, image_size: tuple[int, int]) -> tuple[list[Cota], list[float]]:
    """JSON del modelo → (cotas con posición en píxeles, m² impresos).

    Descarta lo implausible (fuera de 5 cm-10 m, sin posición válida) y repetidos
    en el mismo lugar."""
    width, height = image_size
    cotas: list[Cota] = []
    seen: set[tuple[float, int, int]] = set()
    items = [i for i in (data or {}).get("cotas") or [] if isinstance(i, dict)]
    divisor = _divisor_de_enteros([i.get("texto") for i in items])
    for item in items:
        value = _medida_en_metros(item.get("texto"), divisor)
        x, y = _num(item.get("x")), _num(item.get("y"))
        if value is None or x is None or y is None:
            continue
        if not (MIN_COTA_M <= value <= MAX_COTA_M) or not (0 <= x <= 1) or not (0 <= y <= 1):
            continue
        key = (round(value, 2), round(x * 20), round(y * 20))
        if key in seen:
            continue
        seen.add(key)
        text = f"{value:.2f}"
        cotas.append(Cota(
            text=text, value=round(value, 2),
            x=x * width, y=y * height,
            width=len(text) * 0.012 * width, height=0.02 * height,
            rotated=bool(item.get("vertical")),
        ))
        if len(cotas) >= MAX_COTAS:
            break
    areas: list[float] = []
    for item in (data or {}).get("areas_m2") or []:
        value = _num(item.get("texto") if isinstance(item, dict) else item)
        if value is not None and 0 < value <= 500:
            areas.append(round(value, 2))
    return cotas, areas


def area_check(dual_read: dict | None) -> dict | None:
    """Compara la suma de las piezas leídas con los m² impresos en el plano.

    Se calcula siempre sobre el despiece actual (también después de que el
    operador edita). Devuelve None si el plano no trae m² impresos."""
    areas = [a for a in (dual_read or {}).get("plan_areas_m2") or [] if isinstance(a, (int, float))]
    if not areas:
        return None
    # El total impreso es el valor que iguala la suma de los demás; si no hay, la suma.
    total_plan = None
    if len(areas) > 1:
        top = max(areas)
        rest = sum(areas) - top
        if abs(top - rest) <= max(0.02, 0.03 * top):
            total_plan = top
    if total_plan is None:
        total_plan = sum(areas)
    ia_total = 0.0
    for sector in (dual_read or {}).get("sectores") or []:
        for tramo in sector.get("tramos") or []:
            largo = (tramo.get("largo_m") or {}).get("valor")
            ancho = (tramo.get("ancho_m") or {}).get("valor")
            if isinstance(largo, (int, float)) and isinstance(ancho, (int, float)):
                ia_total += largo * ancho
    diff_pct = abs(ia_total - total_plan) / total_plan * 100 if total_plan else 0.0
    return {
        "ia_m2": round(ia_total, 2),
        "plano_m2": round(total_plan, 2),
        "diff_pct": round(diff_pct, 1),
        "ok": diff_pct <= AREA_TOLERANCE_PCT,
    }


def area_warning(dual_read: dict | None) -> str | None:
    check = area_check(dual_read)
    if not check or check["ok"]:
        return None
    return (
        f"Las piezas leídas suman {check['ia_m2']:.2f} m² y el plano dice "
        f"{check['plano_m2']:.2f} m². Revisá las medidas contra el plano."
    )


def _enlarge_for_reading(img, original: bytes, target: int = 2400) -> bytes:
    """Agranda planos chicos (números finos se pierden) hasta ~2400 px de lado
    largo. Las posiciones son fracciones, no cambian. Sin Pillow útil → original."""
    long_side = max(img.size)
    if long_side >= target:
        return original
    from PIL import Image as _Image

    k = target / long_side
    big = img.convert("RGB").resize((round(img.size[0] * k), round(img.size[1] * k)), _Image.LANCZOS)
    out = io.BytesIO()
    big.save(out, format="JPEG", quality=92)
    return out.getvalue()


def parse_notas(data: dict) -> list[str]:
    """Textos escritos en el plano (pileta, zócalo, frentín…), tal cual los transcribió el modelo."""
    out: list[str] = []
    for n in (data or {}).get("notas") or []:
        t = re.sub(r"\s+", " ", str(n or "")).strip()
        if t and t not in out:
            out.append(t[:120])
    return out[:20]


async def transcribe_cotas(
    image_bytes: bytes, model: str | None = None, notas_out: list[str] | None = None,
    errores: list[str] | None = None,
) -> tuple[list[Cota], list[float]]:
    """Lee por visión las cotas y los m² impresos. Ante cualquier falla devuelve
    ([], []) y el flujo sigue; el motivo queda en `errores` para avisarlo."""
    response = None
    try:
        import anthropic
        from PIL import Image
        from app.core.config import settings

        img = Image.open(io.BytesIO(image_bytes))
        size = img.size
        image_bytes = _enlarge_for_reading(img, image_bytes)
        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        response = await medir("transcribir", model or settings.ANTHROPIC_MODEL, asyncio.wait_for(
                client.messages.create(
                    **params_de_llamada(model or settings.ANTHROPIC_MODEL, 2000),
                    messages=[{"role": "user", "content": [
                        {"type": "image", "source": {
                            "type": "base64", "media_type": "image/jpeg",
                            "data": base64.b64encode(image_bytes).decode(),
                        }},
                        {"type": "text", "text": _PROMPT},
                    ]}],
                ),
                timeout=espera_de(model or settings.ANTHROPIC_MODEL, TRANSCRIBE_TIMEOUT_SECONDS),
            ))
        text = texto_de(response).strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        data = json.loads(text)
        if errores is not None and lectura_fallas.cortada(response):
            errores.append(lectura_fallas.CORTADA)
        if notas_out is not None:
            notas_out.extend(parse_notas(data))
        return parse_transcription(data, size)
    except Exception as e:  # noqa: BLE001 — falla no fatal, el flujo sigue
        logger.warning(f"[vision-cotas] transcripción falló ({type(e).__name__}): {e}")
        if errores is not None:
            errores.append(lectura_fallas.CORTADA if lectura_fallas.cortada(response) else f"{type(e).__name__}: {e}")
        return [], []
