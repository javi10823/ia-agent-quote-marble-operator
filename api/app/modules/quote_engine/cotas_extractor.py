"""Deterministic cota (dimension) extraction from PDF plans.

Extracts dimensional text (e.g. "1.72", "0.60") from the drawing area of a
pdfplumber-loaded page, with precise pixel coordinates in the space of the
rasterized crop image. Handles:
  - Horizontal cotas via extract_words() with use_text_flow=True
  - Rotated (vertical) cotas by manually grouping chars with upright=False
  - Re-join of tokens split by CAD kerning (e.g. ["1", ".74"] → "1.74")
  - Decimal comma normalization ("2,50" → 2.5)
  - Unit heuristic: if ≥80% of values are >100, divide all by 1000 (mm → m)
  - Vertical filter: excludes caratula (top 10%) and footer (bottom 5%)

Coordinates are transformed from PDF points to crop pixels using:
    scale = dpi / 72.0
    x_crop = (x_pdf - crop_offset_x) * scale
    y_crop = (y_pdf - crop_offset_y) * scale

Returns empty list if page has no extractable text (scanned PDFs).
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# A cota is a decimal number with a point or comma (integers are excluded
# to avoid capturing codes, scales, etc.)
# Acepta ".60" (decimal sin el cero inicial, mínimo 2 decimales para no tomar fragmentos como ",9"; común en planos de marmolería: c12).
COTA_REGEX = re.compile(r'^(?:\d+[.,]\d+|[.,]\d{2,3})$')

# Cota entera en metros: "1" escrito por "1,00" (caso Mesada de Marina: el largo total
# era "1" y el extractor lo perdía, entonces el sistema usaba la parcial 0,92).
INT_COTA_REGEX = re.compile(r'^[1-9]$')
MIN_DECIMAL_COTAS_FOR_INT = 4

# Plano acotado en centímetros ("120", "45", "58"): enteros de 2-3 cifras. Se toman como cm
# solo si dominan sobre las cotas decimales (caso Mastrodicasa: la mesada en cm y los únicos
# decimales eran el rótulo de una ventana 2,20/1,80/0,60, que el lector usaba como mesada).
CM_COTA_REGEX = re.compile(r'^[1-9]\d{1,2}$')
CM_RANGO = (10, 600)  # 10 cm a 6 m
MIN_CM_COTAS = 4
CM_SOBRE_DECIMALES = 2  # al menos el doble de enteros en cm que de cotas decimales
# Plano acotado en milímetros ("4300", "1500", "620"): enteros de 3-4 cifras. Se toman como mm solo si
# el plano no está en cm, hay al menos 3 y alguna llega a 1 m o más (un plano en cm no pasa de 600).
MM_COTA_REGEX = re.compile(r'^[1-9]\d{2,3}$')
MM_RANGO = (100, 9999)  # 10 cm a 10 m
MIN_MM_COTAS = 3
MM_MIN_GRANDE = 1000
ROTATED_GAP_PT = 4.0  # hueco vertical que separa dos cotas giradas en la misma columna

# Known prefixes that mark zócalo / alto cotas
PREFIX_PATTERNS = [
    (re.compile(r'^Z=?', re.IGNORECASE), 'Z'),
    (re.compile(r'^ZOC=?', re.IGNORECASE), 'ZOC'),
    (re.compile(r'^H=?', re.IGNORECASE), 'H'),
    (re.compile(r'^h=?', re.IGNORECASE), 'H'),
]


@dataclass
class Cota:
    """A detected dimension in the drawing, in CROP pixel coordinates."""
    text: str                 # original string as extracted ("1.72")
    value: float              # normalized float (1.72)
    x: float                  # crop-space x (pixels, top-left origin)
    y: float                  # crop-space y (pixels, top-left origin)
    width: float              # bbox width in crop pixels
    height: float             # bbox height in crop pixels
    prefix: Optional[str] = None   # "Z", "ZOC", "H" if detected; None for plain cotas
    rotated: bool = False     # True if the cota was vertical in the PDF


def _normalize_value(text: str) -> Optional[float]:
    """Convert '2,50' → 2.5. Returns None if not a valid decimal cota."""
    if not COTA_REGEX.match(text):
        return None
    try:
        return float(text.replace(',', '.'))
    except ValueError:
        return None


AREA_UNIT_REGEX = re.compile(r'^(m2|m²|m\^2|mt2|mts2)$', re.IGNORECASE)


def _is_area_value(w: dict, words: list[dict], gap: float = 14.0) -> bool:
    """True si el número lleva la unidad m2/m² al lado en la misma línea: es una superficie, no un largo."""
    for o in words:
        if o is w:
            continue
        if not AREA_UNIT_REGEX.match(str(o.get('text', '')).strip()):
            continue
        if abs(o.get('top', 0) - w.get('top', 0)) <= 3 and -1 <= o.get('x0', 0) - w.get('x1', 0) <= gap:
            return True
    return False


def _is_standalone(w: dict, words: list[dict], gap: float = 25.0) -> bool:
    """True si ningún otro texto comparte la línea cerca: una cota suelta, no un número dentro de una frase."""
    for o in words:
        if o is w or (o.get('text') == w.get('text') and o.get('x0') == w.get('x0') and o.get('top') == w.get('top')):
            continue
        if abs(o.get('top', 0) - w.get('top', 0)) <= 3:
            if o.get('x0', 0) - w.get('x1', 0) <= gap and w.get('x0', 0) - o.get('x1', 0) <= gap:
                return False
    return True


def _overlaps_any(w: dict, others: list[dict], margin: float = 2.0) -> bool:
    """True si la palabra cae dentro de otra (fragmentos de una cota ya leída)."""
    for o in others:
        if (w.get('x0', 0) >= o.get('x0', 0) - margin and w.get('x1', 0) <= o.get('x1', 0) + margin
                and w.get('top', 0) >= o.get('top', 0) - margin and w.get('bottom', 0) <= o.get('bottom', 0) + margin):
            return True
    return False


def _detect_prefix(text: str) -> tuple[Optional[str], str]:
    """If text starts with a known prefix, strip it and return (prefix, rest)."""
    for pat, name in PREFIX_PATTERNS:
        m = pat.match(text)
        if m:
            return name, text[m.end():].strip()
    return None, text


_UNIDAD_RE = re.compile(r'^(?P<num>\d+(?:[.,]\d+)?)\s*(?P<u>mm|cm|mts?|m)$', re.IGNORECASE)
_SOLO_UNIDAD_RE = re.compile(r'^(mm|cm|mts?|m)\.?$', re.IGNORECASE)
_NUM_RE = re.compile(r'^\d+(?:[.,]\d+)?$')
_L_IGUAL_RE = re.compile(r'^L=\s*(?P<num>\d+(?:[.,]\d+)?)$')


def _a_metros(num: str, unidad: str) -> str:
    """'320' + 'cm' -> '3.20'; '1,50' + 'm' -> '1.50'; '4300' + 'mm' -> '4.30'."""
    v = float(num.replace(',', '.'))
    u = unidad.lower()
    if u == 'cm':
        v /= 100.0
    elif u == 'mm':
        v /= 1000.0
    return f'{v:.2f}'


def _normalizar_unidades(words: list[dict]) -> list[dict]:
    """Cotas escritas con unidad ("1.50m", "320 cm", "62cm") o con "L=": se pasan a
    metros con dos decimales para que sigan el camino normal de las cotas decimales.
    La unidad suelta ("320" + "cm" como dos palabras) se une si está pegada en la misma línea.
    """
    out: list[dict] = []
    usadas: set[int] = set()
    ordenadas = sorted(range(len(words)), key=lambda i: (round(words[i].get('top', 0)), words[i].get('x0', 0)))
    for pos, i in enumerate(ordenadas):
        if i in usadas:
            continue
        w = dict(words[i])
        t = str(w.get('text', '')).strip()
        # "ZÓCALO 10 cm", "espesor 2 cm": una especificación, no una cota del dibujo.
        # Hay una palabra de texto (>=3 letras) antes en la misma línea.
        es_spec = any(
            len(str(o.get('text', '')).strip().rstrip(':=')) >= 3
            and str(o.get('text', '')).strip().rstrip(':=').isalpha()
            and not _SOLO_UNIDAD_RE.match(str(o.get('text', '')).strip())
            and abs(o.get('top', 0) - w.get('top', 0)) < 3
            and o.get('x1', 0) <= w.get('x0', 0) + 1
            for k, o in enumerate(words) if k != i
        )
        m = _UNIDAD_RE.match(t)
        if es_spec:
            pass
        elif m:
            w['text'] = _a_metros(m.group('num'), m.group('u'))
        elif _L_IGUAL_RE.match(t):
            w['text'] = _a_metros(_L_IGUAL_RE.match(t).group('num'), 'm')
        elif _NUM_RE.match(t) and not w.get('_rotated') and pos + 1 < len(ordenadas):
            j = ordenadas[pos + 1]
            nxt = words[j]
            if (_SOLO_UNIDAD_RE.match(str(nxt.get('text', '')).strip())
                    and abs(nxt.get('top', 0) - w.get('top', 0)) < 3
                    and -1 <= nxt.get('x0', 0) - w.get('x1', 0) <= 10):
                w['text'] = _a_metros(t, str(nxt['text']).strip().rstrip('.'))
                w['x1'] = nxt.get('x1', w.get('x1'))
                usadas.add(j)
        out.append(w)
    return out


def _rejoin_adjacent_numeric_tokens(words: list[dict]) -> list[dict]:
    """Fuse adjacent tokens that together form a valid decimal cota.

    CAD fonts sometimes split "1.74" into ["1", ".74"] or ["1.", "74"].
    This pass joins them before regex filtering.

    Criterion:
      - same line (diff in `top` < 2pt)
      - horizontal gap (word2.x0 - word1.x1) < 3pt
      - concatenated text matches COTA_REGEX
    """
    if not words:
        return []

    # Sort by top then x0 so adjacent tokens are near each other in the list
    sorted_words = sorted(words, key=lambda w: (w.get("top", 0), w.get("x0", 0)))
    out: list[dict] = []
    skip = set()

    for i, w in enumerate(sorted_words):
        if i in skip:
            continue
        merged = dict(w)
        j = i + 1
        while j < len(sorted_words):
            nxt = sorted_words[j]
            same_line = abs(nxt.get("top", 0) - merged.get("top", 0)) < 2
            gap = nxt.get("x0", 0) - merged.get("x1", 0)
            if not same_line or gap > 3 or gap < -1:
                break
            combined = merged["text"] + nxt["text"]
            if COTA_REGEX.match(combined):
                merged["text"] = combined
                merged["x1"] = nxt.get("x1", merged["x1"])
                merged["bottom"] = max(merged.get("bottom", 0), nxt.get("bottom", 0))
                skip.add(j)
                j += 1
            else:
                break
        out.append(merged)

    return out


def _extract_flipped_words(page, table_x0: float) -> tuple[list[dict], list[tuple]]:
    """Texto girado 180° (hoja vertical exportada rotada): los caracteres vienen en
    orden de lectura de derecha a izquierda y pdfplumber los parte en dígitos sueltos.
    Se agrupan por línea y se leen en orden de flujo (x decreciente).

    Devuelve (pseudo-palabras, cajas de los caracteres usados) para quitar las
    palabras rotas de la lista normal.
    """
    try:
        flipped = []
        for c in page.chars:
            m = c.get('matrix') or ()
            if (len(m) >= 4 and m[0] < 0 and m[3] < 0
                    and abs(m[1]) < abs(m[0]) * 0.2 and c.get('x0', 0) < table_x0):
                flipped.append(c)
    except Exception:
        return [], []
    if not flipped:
        return [], []

    lines: dict[int, list] = defaultdict(list)
    for c in flipped:
        lines[round(c.get('top', 0) / 3)].append(c)

    words: list[dict] = []
    for chars_line in lines.values():
        ordered = sorted(chars_line, key=lambda c: -c.get('x0', 0))
        groups: list[list] = []
        for c in ordered:
            if groups and groups[-1][-1].get('x0', 0) - c.get('x1', 0) <= ROTATED_GAP_PT:
                groups[-1].append(c)
            else:
                groups.append([c])
        for chars in groups:
            text = ''.join(c.get('text', '') for c in chars)
            if not text.strip():
                continue
            words.append({
                'text': text,
                'x0': min(c.get('x0', 0) for c in chars),
                'x1': max(c.get('x1', 0) for c in chars),
                'top': min(c.get('top', 0) for c in chars),
                'bottom': max(c.get('bottom', 0) for c in chars),
            })
    boxes = [(c.get('x0', 0), c.get('top', 0), c.get('x1', 0), c.get('bottom', 0)) for c in flipped]
    return words, boxes


def _extract_rotated_cotas(page, table_x0: float) -> list[dict]:
    """Detect vertical (rotated) cotas by grouping chars with upright=False.

    pdfplumber's extract_words() concatenates rotated chars in the wrong
    order (top→bottom instead of bottom→top), so "0.75" comes out as "57.0".
    We group chars by x-column and sort by `top` descending to get the
    correct string.

    Returns a list of pseudo-word dicts compatible with the horizontal flow:
      {text, x0, x1, top, bottom, rotated=True}
    """
    try:
        rotated_chars = [
            c for c in page.chars
            if not c.get('upright', True) and c.get('x0', 0) < table_x0
        ]
    except Exception:
        return []

    if not rotated_chars:
        return []

    # Cluster by x0 (same column = ~3pt tolerance)
    cols: dict[int, list] = defaultdict(list)
    for c in rotated_chars:
        key = round(c.get('x0', 0) / 3)
        cols[key].append(c)

    pseudo_words: list[dict] = []
    for _, col_chars in cols.items():
        # Varias cotas pueden compartir columna (cadena de cotas verticales): se separan donde
        # hay un hueco vertical entre caracteres, si no "0,59"+"0,98"+"0,60" se pegan en un solo texto.
        ordered = sorted(col_chars, key=lambda c: -c.get('top', 0))
        groups: list[list] = []
        for c in ordered:
            if groups and groups[-1][-1].get('top', 0) - c.get('bottom', 0) <= ROTATED_GAP_PT:
                groups[-1].append(c)
            else:
                groups.append([c])
        for chars in groups:
            if len(chars) < 2:
                continue
            # Texto girado en sentido horario (matriz b < 0) se lee de arriba hacia abajo:
            # "4" arriba y "5" abajo es 45, no 54 (caso Mastrodicasa).
            m = chars[0].get('matrix') or ()
            if len(m) >= 2 and m[1] < 0:
                chars = list(reversed(chars))
            text = ''.join(c.get('text', '') for c in chars)
            if not text.strip():
                continue
            xs = [c.get('x0', 0) for c in chars]
            x1s = [c.get('x1', 0) for c in chars]
            tops = [c.get('top', 0) for c in chars]
            bottoms = [c.get('bottom', 0) for c in chars]
            pseudo_words.append({
                'text': text,
                'x0': min(xs),
                'x1': max(x1s),
                'top': min(tops),
                'bottom': max(bottoms),
                '_rotated': True,
            })

    return pseudo_words


def _apply_mm_heuristic(values: list[float]) -> tuple[list[float], bool]:
    """If ≥80% of values are >100, assume mm and divide by 1000.

    Returns (possibly_converted_values, was_converted).
    """
    if not values:
        return values, False
    big_count = sum(1 for v in values if v > 100)
    if big_count / len(values) >= 0.8:
        converted = [v / 1000.0 for v in values]
        logger.warning(
            f"[cotas] MM heuristic triggered: {big_count}/{len(values)} values >100. "
            f"Original: {values} → converted to meters: {converted}"
        )
        return converted, True
    return values, False


def extract_cotas_from_drawing(
    page,
    table_x0: float,
    dpi: int = 300,
    crop_offset_x: float = 0.0,
    crop_offset_y: float = 0.0,
) -> list[Cota]:
    """Extract dimensional cotas from the drawing area of a page.

    Args:
        page: pdfplumber Page object
        table_x0: x-coordinate (in PDF points) where the right-side table starts.
                  Only words with x0 < table_x0 are considered (drawing area).
        dpi: DPI of the rasterized crop image that will be shown to the LLM.
             Used to transform coordinates from PDF points to crop pixels.
        crop_offset_x: x-offset (in PDF points) of the crop origin. Default 0
                       (crop starts at left edge). Used by V2 sector crops.
        crop_offset_y: y-offset (in PDF points) of the crop origin. Default 0.

    Returns:
        List of Cota objects with coordinates already in crop-pixel space.
        Empty list if no cotas found (scanned PDFs, or no decimal numbers
        in the drawing area).
    """
    if not page:
        return []

    try:
        # Horizontal text flow
        raw_words = page.extract_words(use_text_flow=True) or []
    except Exception as e:
        logger.warning(f"[cotas] extract_words failed: {e}")
        raw_words = []

    # Add rotated cotas as pseudo-words
    rotated_words = _extract_rotated_cotas(page, table_x0)
    flipped_words, flipped_boxes = _extract_flipped_words(page, table_x0)
    if flipped_boxes:
        def _en_texto_girado(w: dict) -> bool:
            cx = (w.get('x0', 0) + w.get('x1', 0)) / 2
            cy = (w.get('top', 0) + w.get('bottom', 0)) / 2
            return any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in flipped_boxes)
        raw_words = [w for w in raw_words if not _en_texto_girado(w)]
    all_words = list(raw_words) + rotated_words + flipped_words

    # Filter by drawing region (x < table_x0)
    drawing_words = [w for w in all_words if w.get('x0', 0) < table_x0]

    # Vertical filter: exclude caratula (top 10%) and footer (bottom 5%)
    page_h = float(getattr(page, 'height', 0) or 0)
    if page_h > 0:
        caratula_y = page_h * 0.10
        footer_y = page_h * 0.95
        # La carátula es una zona con TEXTO descriptivo (título, fecha, escala).
        # Si arriba solo hay números sueltos, es el dibujo que llega al borde
        # (ej: una cota de 5,00 m sobre la mesada más larga): no se descarta.
        arriba = [w for w in drawing_words if w.get('top', 0) <= caratula_y]
        hay_caratula = sum(
            1 for w in arriba if len(str(w.get('text', ''))) > 3 and not re.search(r'\d', str(w.get('text', '')))
        ) >= 2
        drawing_words = [
            w for w in drawing_words
            if (not hay_caratula or w.get('top', 0) > caratula_y) and w.get('top', 0) < footer_y
        ]

    # Re-join adjacent tokens split by kerning
    drawing_words = _rejoin_adjacent_numeric_tokens(drawing_words)
    drawing_words = _normalizar_unidades(drawing_words)

    # Parse each word into a Cota (if valid)
    raw_cotas: list[tuple[dict, float, Optional[str]]] = []
    areas_excluidas: list[str] = []
    int_words: list[dict] = []  # cotas enteras en metros ("1" = 1,00 m), se suman al final
    cm_words: list[dict] = []  # enteros de 2-3 cifras: cotas en cm si el plano está en cm
    mm_words: list[dict] = []  # enteros de 3-4 cifras: cotas en mm si el plano está en mm
    for w in drawing_words:
        text = str(w.get('text', '')).strip()
        if not text:
            continue
        prefix, rest = _detect_prefix(text)
        value = _normalize_value(rest)
        if not w.get('_rotated') and _is_area_value(w, [o for o in all_words if not o.get('_rotated')]):
            areas_excluidas.append(text)  # "1,53 m2": superficie impresa, nunca un largo
            continue
        if value is None:
            if prefix is None and MM_COTA_REGEX.match(rest) and MM_RANGO[0] <= int(rest) <= MM_RANGO[1]:
                mm_words.append(w)
            if prefix is None and INT_COTA_REGEX.match(rest) and not w.get('_rotated'):
                int_words.append(w)
            elif prefix is None and CM_COTA_REGEX.match(rest) and CM_RANGO[0] <= int(rest) <= CM_RANGO[1]:
                cm_words.append(w)
            continue
        # Out-of-range filter (pre-heuristic): allow 0.04-10 (m) and 40-10000 (mm)
        if not (0.04 <= value <= 10000):
            continue
        raw_cotas.append((w, value, prefix))

    horizontales = [o for o in all_words if not o.get('_rotated')]
    cm_solos = [w for w in cm_words if w.get('_rotated') or _is_standalone(w, horizontales)]
    en_cm = len(cm_solos) >= MIN_CM_COTAS and len(cm_solos) >= CM_SOBRE_DECIMALES * len(raw_cotas)

    mm_solos: list[dict] = []
    for w in mm_words:
        if not (w.get('_rotated') or _is_standalone(w, horizontales)):
            continue
        # La misma cota vertical puede venir dos veces (texto girado y letra por letra según la versión de pdfplumber).
        if any(o.get('text') == w.get('text') and abs(o.get('x0', 0) - w.get('x0', 0)) < 8
               and abs(o.get('top', 0) - w.get('top', 0)) < 40 for o in mm_solos):
            continue
        mm_solos.append(w)
    en_mm = (not en_cm and len(mm_solos) >= MIN_MM_COTAS
             and any(int(str(w.get('text')).strip()) >= MM_MIN_GRANDE for w in mm_solos)
             and len(mm_solos) >= CM_SOBRE_DECIMALES * len(raw_cotas))

    if not raw_cotas and not en_cm and not en_mm:
        logger.info("[cotas] No decimal cotas found in drawing area")
        return []

    # Apply mm → m heuristic on all values at once (consistent conversion)
    values = [v for _, v, _ in raw_cotas]
    converted, was_mm = _apply_mm_heuristic(values)

    if en_cm and not was_mm:
        # Un plano se acota en una sola unidad: en uno en cm, los decimales sueltos son rótulos
        # (medidas de ventana 2,20/1,80/0,60, niveles, escala) y el lector los tomaba como mesada.
        logger.info(f"[cotas] plano en cm: {[w.get('text') for w in cm_solos]}; "
                    f"se descartan los decimales {[w.get('text') for w, _, _ in raw_cotas]}")
        raw_cotas = [(w, int(str(w.get('text')).strip()), None) for w in cm_solos]
        converted = [int(str(w.get('text')).strip()) / 100 for w in cm_solos]

    if en_mm and not en_cm:
        logger.info(f"[cotas] plano en mm: {[w.get('text') for w in mm_solos]}; "
                    f"se descartan los decimales {[w.get('text') for w, _, _ in raw_cotas]}")
        raw_cotas = [(w, int(str(w.get('text')).strip()), None) for w in mm_solos]
        converted = [int(str(w.get('text')).strip()) / 1000 for w in mm_solos]
        was_mm = True

    # Enteros 1-9 como metros: solo en un plano en metros (no mm) con varias cotas decimales,
    # para no tomar números de lámina o de ítem de un plano en otra unidad.
    if int_words and not was_mm and not en_cm and len(raw_cotas) >= MIN_DECIMAL_COTAS_FOR_INT:
        solos = [w for w in int_words if _is_standalone(w, all_words) and not _overlaps_any(w, [r[0] for r in raw_cotas])]
        for w in solos:
            raw_cotas.append((w, float(str(w.get('text')).strip()), None))
        converted = list(converted) + [float(str(w.get('text')).strip()) for w in solos]

    # Build final Cotas with coordinates in crop-pixel space
    scale = dpi / 72.0
    cotas: list[Cota] = []
    for (w, _orig_value, prefix), final_value in zip(raw_cotas, converted):
        # Final range check (in meters) — exclude anything still out of range
        if not (0.04 <= final_value <= 10):
            continue
        x0_pt = float(w.get('x0', 0)) - crop_offset_x
        y0_pt = float(w.get('top', 0)) - crop_offset_y
        x1_pt = float(w.get('x1', 0)) - crop_offset_x
        y1_pt = float(w.get('bottom', 0)) - crop_offset_y
        x_crop = x0_pt * scale
        y_crop = y0_pt * scale
        width_crop = (x1_pt - x0_pt) * scale
        height_crop = (y1_pt - y0_pt) * scale

        cotas.append(Cota(
            text=str(w.get('text', '')),
            value=round(final_value, 4),
            x=round(x_crop, 1),
            y=round(y_crop, 1),
            width=round(width_crop, 1),
            height=round(height_crop, 1),
            prefix=prefix,
            rotated=bool(w.get('_rotated', False)),
        ))

    # Sort top-left → bottom-right for predictable output
    cotas.sort(key=lambda c: (c.y, c.x))

    if areas_excluidas:
        logger.info(f"[cotas] superficies m2 excluidas de los largos: {areas_excluidas}")
    logger.info(
        f"[cotas] Extracted {len(cotas)} cotas from drawing "
        f"(mm_heuristic={was_mm}, dpi={dpi}): "
        f"{[(c.text, c.value) for c in cotas]}"
    )
    return cotas


def format_cotas_for_prompt(cotas: list[Cota]) -> str:
    """Format cotas as a structured context block to inject into the LLM prompt.

    The coordinates are in pixels of the cropped drawing image, so the LLM
    can associate each number with a position on the image it sees.
    """
    if not cotas:
        return ""

    lines = [
        "COTAS DETECTADAS EN EL DIBUJO (fuente de verdad — NO inventes otros números):",
        "Coordenadas en píxeles de la imagen adjunta (origen top-left). Tu trabajo es",
        "geométrico: decidir qué cota es largo, ancho, zócalo, etc. usando la posición.",
        "",
    ]
    for c in cotas:
        prefix_str = f" [prefix={c.prefix}]" if c.prefix else ""
        rot_str = " (rotada)" if c.rotated else ""
        lines.append(
            f"- {c.value:.2f} m  @ (x={c.x:.0f}, y={c.y:.0f})"
            f"{prefix_str}{rot_str}"
        )
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════
# Specs extraction — leyendas / tablas de características
# ═══════════════════════════════════════════════════════
#
# El plano normalmente tiene, al costado del dibujo o debajo, una tabla de
# características con texto tipo "ZOCALOS: 5 cm de altura", "PILETA: Johnson
# LUXOR COMPACT SI71", "MATERIAL: Purastone Blanco Paloma", etc.
#
# `extract_cotas_from_drawing` ignora todo esto porque filtra por decimales
# y excluye el área de la tabla (x0 >= table_x0). Resultado: los modelos de
# visión NO reciben los datos explícitos del plano y terminan reportando
# como "ambigüedad" cosas que están escritas literalmente al lado del dibujo.
#
# Esta extractor capta TODO el texto legible (sin filtro numérico) de áreas
# candidatas a leyenda y lo formatea para inyectar en el prompt.

# Keys conocidas — líneas con alguna de estas se consideran "spec útil"
_SPEC_KEYS = (
    "zocalo", "zócalo", "zocalos", "zócalos",
    "pileta", "bacha",
    "material", "mármol", "marmol", "granito", "silestone", "dekton",
    "neolith", "purastone", "puraprima", "laminatto", "quartz",
    "espesor", "20mm", "30mm", "2cm", "3cm",
    "frentin", "faldón", "faldon",
    "regrueso", "buña", "buna",
    "pulido", "pulida", "canto",
    "color", "terminación", "terminacion",
    "altura", "cm de altura",
)


def _is_spec_line(text: str) -> bool:
    """True si la línea parece contener una especificación útil (no un número suelto)."""
    t = text.lower().strip()
    if not t or len(t) < 3:
        return False
    # Solo un número → es una cota, no spec
    if COTA_REGEX.match(t):
        return False
    return any(k in t for k in _SPEC_KEYS)


MAX_ZOCALOS_REPETIDOS = 5


def _rotated_spec_lines(page, table_x0: float) -> list[str]:
    """Texto escrito en vertical (de abajo hacia arriba) como líneas: pdfplumber lo entrega letra por letra."""
    try:
        chars = [c for c in (page.chars or []) if not c.get("upright", True)
                 and str(c.get("text", "")).strip() and c.get("x0", 0) < table_x0]
    except Exception:
        return []
    columnas: dict[int, list[dict]] = {}
    for c in chars:
        columnas.setdefault(round(c.get("x0", 0) / 2), []).append(c)
    lineas: list[str] = []
    for col in columnas.values():
        col.sort(key=lambda c: -c.get("top", 0))
        txt, prev = "", None
        for c in col:
            size = float(c.get("size") or 8)
            if prev is not None and prev.get("top", 0) - c.get("bottom", 0) > 0.35 * size:
                txt += " "
            txt += str(c.get("text", ""))
            prev = c
        if _is_spec_line(txt):
            lineas.append(txt.strip())
    return lineas


def _group_words_into_lines(words: list[dict], y_tolerance: float = 3.0) -> list[str]:
    """Agrupa words por línea (misma `top` ± tolerancia) y ordena x0."""
    if not words:
        return []
    sorted_ws = sorted(words, key=lambda w: (w.get("top", 0), w.get("x0", 0)))
    lines: list[list[dict]] = []
    for w in sorted_ws:
        if lines and abs(w.get("top", 0) - lines[-1][-1].get("top", 0)) < y_tolerance:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [
        " ".join(str(w.get("text", "")).strip() for w in ln if w.get("text"))
        for ln in lines
    ]


_NEGACIONES_NOTA = ("sin", "no")


def extract_specs_from_table(page, table_x0: float) -> list[str]:
    """Extraé líneas de la tabla de características / leyenda del plano.

    Captura texto a la DERECHA de table_x0 (típicamente la tabla de
    especificaciones) y también el margen inferior del área del dibujo
    (notas "ZOCALOS 5 cm", etc.). Filtra por keywords conocidas para
    descartar ruido (nombre del estudio, logo, escalas, etc.).
    """
    if not page:
        return []
    try:
        raw_words = page.extract_words(use_text_flow=True) or []
    except Exception as e:
        logger.warning(f"[specs] extract_words failed: {e}")
        return []

    # Tabla lateral: x0 >= table_x0. Además, capturamos cualquier texto del
    # dibujo que matchee keywords (notas al pie tipo "ZOCALOS 5 cm altura").
    # Fuentes sin tabla de caracteres (Ñ de AutoCAD): pdfplumber da «(cid:NN)»; se decodifica.
    from app.modules.quote_engine.notas_servicios import decodificar_cid
    raw_words = [{**w, "text": decodificar_cid(str(w.get("text", "")))} for w in raw_words]
    page_h = float(getattr(page, "height", 0) or 0)
    footer_cutoff = page_h * 0.95 if page_h else float("inf")
    caratula_cutoff = page_h * 0.05 if page_h else 0

    table_words = [
        w for w in raw_words
        if w.get("x0", 0) >= table_x0 and caratula_cutoff < w.get("top", 0) < footer_cutoff
    ]
    drawing_words_with_spec_kw = [
        w for w in raw_words
        if w.get("x0", 0) < table_x0
        and any(k in str(w.get("text", "")).lower() for k in _SPEC_KEYS)
    ]

    # La palabra clave sola pierde el resto de la línea («ZOCALOS» sin «6 CMS ALTO»): se suman las
    # palabras que siguen pegadas a la derecha en la misma línea.
    en_dibujo = [w for w in raw_words if w.get("x0", 0) < table_x0]
    con_resto: list[dict] = list(drawing_words_with_spec_kw)
    for kw in drawing_words_with_spec_kw:
        ultimo = kw
        for o in sorted((o for o in en_dibujo if abs(o.get("top", 0) - kw.get("top", 0)) < 3 and o.get("x0", 0) > kw.get("x0", 0)),
                        key=lambda o: o.get("x0", 0)):
            if o.get("x0", 0) - ultimo.get("x1", 0) > 14:
                break
            con_resto.append(o)
            ultimo = o
        # La negación de la izquierda también es parte de la nota: «SIN ZÓCALO» no puede quedar en «ZÓCALO».
        izq = [o for o in en_dibujo
               if abs(o.get("top", 0) - kw.get("top", 0)) < 3 and o.get("x1", 0) <= kw.get("x0", 0) + 1
               and kw.get("x0", 0) - o.get("x1", 0) <= 14
               and str(o.get("text", "")).strip().lower().strip(".,:;") in _NEGACIONES_NOTA]
        con_resto.extend(izq)
    unicos = {id(w): w for w in table_words + con_resto}
    lines = _group_words_into_lines(list(unicos.values())) + _rotated_spec_lines(page, table_x0)
    specs = [ln for ln in lines if _is_spec_line(ln)]
    # Dedup preservando orden; el texto de zócalo repetido se conserva (uno por lado donde está escrito).
    seen: set[str] = set()
    out: list[str] = []
    repetidos = 0
    for s in specs:
        key = s.lower().strip()
        if key not in seen:
            seen.add(key)
            out.append(s.strip())
        elif "zocalo" in key.replace("ó", "o") and repetidos < MAX_ZOCALOS_REPETIDOS:
            repetidos += 1
            out.append(s.strip())
    # Un fragmento suelto («ZOCALOS») de un rótulo que ya está completo («ZOCALOS 6 CMS ALTO») sobra:
    # según la versión de pdfplumber el texto girado aparece entero y también por partes.
    completos = [o.lower() for o in out]
    out = [o for o in out if not any(c != o.lower() and c.startswith(o.lower() + " ") for c in completos)]
    out += rotulos_de_apoyo(page)
    logger.info(f"[specs] Extracted {len(out)} spec lines from table/legend: {out}")
    return out


_APOYO_RE = re.compile(r"colocaci[oó]n\s+sobre\s+(\w+)", re.I)
PREFIJO_APOYO = "Rótulo de apoyo del plano: "


def rotulos_de_apoyo(page) -> list[str]:
    """Rótulos «Colocación sobre ménsulas» / «Colocación sobre mueble bajo mesada»: cada tipo de
    apoyo distinto rotula una mesada distinta. Se pasan al modelo como texto del plano y sirven
    para avisar si arma menos mesadas que tipos de apoyo."""
    try:
        texto = page.extract_text() or ""
    except Exception:  # noqa: BLE001
        return []
    vistos: dict[str, str] = {}
    for ln in texto.splitlines():
        m = _APOYO_RE.search(ln)
        if m:
            vistos.setdefault(m.group(1).lower(), ln.strip())
    return [PREFIJO_APOYO + v for v in vistos.values()]


def format_specs_for_prompt(specs: list[str]) -> str:
    """Formatea las especificaciones como bloque para inyectar en el prompt."""
    if not specs:
        return ""
    lines = [
        "ESPECIFICACIONES EXPLÍCITAS DEL PLANO (texto literal — NO las marques como ambigüedad):",
        "Si alguna de estas líneas cubre un dato (altura de zócalo, modelo de pileta, material,",
        "espesor, etc.), usá ese valor directo y NO reportes 'no especificado' en ambiguedades.",
        "",
    ]
    for s in specs:
        lines.append(f"- {s}")
    return "\n".join(lines)


def format_cotas_and_specs(cotas: list[Cota], specs: list[str]) -> str:
    """Combine cotas + specs en un único bloque de contexto."""
    parts = []
    cotas_block = format_cotas_for_prompt(cotas)
    if cotas_block:
        parts.append(cotas_block)
    specs_block = format_specs_for_prompt(specs)
    if specs_block:
        parts.append(specs_block)
    return "\n\n".join(parts)
