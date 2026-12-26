"""Despiece de un plano SIN texto a partir de las cotas ya transcriptas.

La IA solo ARMA las piezas con números que ya están escritos en el plano: cada
largo/ancho es una cota o la suma de 2-3 cotas seguidas (ej. 0,59 + 0,60 en una L).
El código valida que cada sumando exista entre las cotas transcriptas, calcula la
suma y marca VERIFICAR toda medida que sea suma. Después se contrasta con los m²
impresos. Las funciones puras no usan DB ni LLM.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re

from app.modules.quote_engine import lectura_fallas
from app.modules.usage.registro import registrar_uso

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 60.0  # los modelos 5.x piensan antes de responder
EPS = 0.006
MAX_FALLBACK_DIFF_PCT = 25.0

_PROMPT = """Armá el despiece de este plano de marmolería. NO midas ni calcules sobre el dibujo: usá SOLO las cotas ya transcriptas que te paso.

Cotas transcriptas (metros): {cotas}
Superficies impresas en el plano (m²): {areas}
Textos escritos en el plano: {notas}

Devolvé SOLO JSON:
{{"mesadas": [{{"nombre": "Mesada 1", "con_pileta": true, "superficie_impresa_m2": 1.53,
  "tramos": [{{"largo": [1.36], "ancho": [0.60]}}, {{"largo": [0.59, 0.60], "ancho": [0.60]}}]}}]}}

Si la segunda pata de una L está acotada por afuera (la cota recorre todo el lado de la L e incluye la esquina que ya cubre el primer tramo), ponela así, con "menos" = la profundidad del primer tramo:
{{"largo": [1.80], "menos": [0.62], "ancho": [0.62]}}

Reglas:
- Cada pata necesita una cota en SU propio eje. Las cotas que recorren el mismo eje que otra pata (ej. 2,16 y 1,54 verticales, una por afuera y otra por adentro de la misma pata vertical) NO son el largo de la pata que corre en el otro eje. Si una pata no tiene cota propia, dejá su "largo" vacío []: el operador lo carga. No lo calcules restando cotas de otro eje.
- Cada mesada es una pieza dibujada. Si tiene forma de L o U, partila en tramos rectangulares (uno por pata) y que NO se superpongan.
- En una L con cotas exteriores, la esquina se cuenta UNA sola vez: el primer tramo la incluye (largo completo × su profundidad) y la otra pata va con "menos" = esa profundidad. Sin "menos", la esquina quedaría contada dos veces.
- "largo" y "ancho" son listas de cotas de la lista de arriba. Un solo número si la medida está escrita tal cual. Si el lado está acotado en dos o tres cotas seguidas (ej. 0,59 y 0,60 una detrás de la otra), poné esas cotas y yo las sumo.
- La profundidad (ancho) de una mesada es la cota CHICA (típicamente 0,45 a 0,70 m) que se repite en las patas. Si una misma cota chica figura dos veces (ej. 0,50 y 0,50), esa es la profundidad de las dos patas.
- Dos cotas seguidas sobre el mismo lado (ej. 0,59 y 0,60) son UN solo largo (su suma, 1,19): nunca uses una sola de las dos como medida de una pieza, ni como profundidad.
- Si la pata de una L está acotada con cotas seguidas por afuera, su largo es esa suma menos la profundidad del otro tramo: {{"largo": [0.59, 0.60], "menos": [0.50], "ancho": [0.50]}}.
- NUNCA pongas un número que no esté en la lista de cotas. Si no podés determinar una medida, dejá la lista vacía [].
- Cada mesada lleva "superficie_impresa_m2": la superficie del plano que le corresponde (de la lista de arriba).
- Usá las superficies impresas para chequear tu armado: largo × ancho de los tramos de una mesada debería dar su superficie. Si no alcanza, falta una pata de la L: está acotada con dos o tres cotas seguidas en otro lado del dibujo.
- La pileta, el anafe y las medidas de artefactos no son tramos.
- Un recuadro rotulado "revestimiento" o "símil madera" NO es piedra: no lo agregues como faldón ni como pieza. El lateral de una isla (que baja hasta el piso) sí es una pieza: ponelo como faldón con "lado": "lateral", "largo" = la profundidad de la isla (ej. 0,71) y "alto" = la cota de altura que figura en la vista lateral de la isla (ej. 0,90); no lo dejes con "alto": null.
- Alzadas y faldones/frentines: si un texto del plano nombra alguno ("Alzada", "Faldón 4 cm"), agregalo en "extras" de la mesada a la que pertenece: {{"tipo": "alzada" | "faldon", "largo": [cotas], "alto": 0.65, "tramo": 1, "lado": "trasero"}}. "largo" sale de las cotas de arriba (una, o dos/tres seguidas) y "alto" de las cotas o de los textos del plano; la cota chica que figura junto al texto del extra es su alto. No los infieras del dibujo si ningún texto los nombra.
- Zócalos: en la planta un zócalo se ve como una barra fina (0,03 a 0,08 m de espesor) paralela a un borde de la mesada que da contra la pared, por fuera del contorno (a veces separada unos milímetros), o el plano lo nombra con un texto ("Zócalo de granito 0,10"). Recorré los 4 lados de cada tramo y agregá un extra por cada lado con barra: {{"tipo": "zocalo", "tramo": 1, "lado": "trasero" | "cabecera", "alto": 0.10}}. "trasero" = un lado LARGO del tramo; "cabecera" = un lado CORTO (extremo) del tramo. NO pongas "largo": lo calcula el sistema con las medidas del tramo. "alto" = la altura escrita en el texto del zócalo o la cota chica a su lado; si no hay, null. Nunca agregues zócalo en un lado libre (el frente o el borde que da al paso), ni en el contorno de la pileta o del revestimiento.{finas}"""


MAX_BARRA_FINA_M = 0.08


def cotas_barra_fina(cotas: list[float]) -> list[float]:
    """Cotas chicas (≤ 8 cm): en una planta suelen ser el espesor de un zócalo dibujado."""
    return sorted({round(c, 2) for c in cotas if 0 < c <= MAX_BARRA_FINA_M})


def hint_barras_finas(cotas: list[float]) -> str:
    finas = cotas_barra_fina(cotas)
    if not finas:
        return ""
    txt = ", ".join(f"{c:.2f}" for c in finas)
    return (f"\n- Se leyeron cotas de {txt} m: puede ser el espesor de una barra fina dibujada (zócalo). "
            "Buscá esa barra en el dibujo y agregala en \"extras\" solo si realmente la ves dibujada.")


MAX_LARGO_ROTULO = 30  # un rótulo de zócalo es corto ("ZOCALOS 6 CMS ALTO"); una nota general no


def zocalos_rotulados(notas: list[str] | None) -> int:
    """Cuántas veces el plano escribe «zócalo» como rótulo (una por lado que lo lleva)."""
    return sum(1 for n in notas or []
               if "zocalo" in str(n).lower().replace("ó", "o") and len(str(n).strip()) <= MAX_LARGO_ROTULO)


def hint_zocalos_rotulados(notas: list[str] | None) -> str:
    n = zocalos_rotulados(notas)
    if n < 2:
        return ""
    return (f"\n- El plano escribe «zócalo» {n} veces como rótulo, cada uno junto al lado que lo lleva: "
            f"hay {n} zócalos (un lado por rótulo), sin sumar otros lados que no tengan rótulo ni barra dibujada.")


def _match(value: float, cotas: list[float]) -> float | None:
    for c in cotas:
        if abs(c - value) <= EPS:
            return c
    return None


def _field(parts, cotas: list[float]) -> tuple[dict, bool]:
    """Lista de cotas → FieldValue. Devuelve (campo, es_suma)."""
    nums = []
    for p in parts if isinstance(parts, list) else []:
        try:
            v = float(str(p).replace(",", "."))
        except ValueError:
            return _empty("Una medida no es un número"), False
        m = _match(v, cotas)
        if m is None:
            return _empty(f"{v} no figura entre las cotas leídas"), False
        nums.append(m)
    if not nums or len(nums) > 3:
        return _empty("No se pudo determinar la medida"), False
    total = round(sum(nums), 3)
    if len(nums) == 1:
        return {"opus": None, "sonnet": None, "valor": total, "status": "CONFIRMADO"}, False
    suma = " + ".join(f"{n:.2f}" for n in nums)
    return {
        "opus": None, "sonnet": None, "valor": total, "status": "UNANCHORED",
        "unanchored_reason": f"Suma de cotas del plano ({suma} = {total:.2f}): verificá que sean seguidas",
    }, True


def _apply_menos(field: dict, menos, cotas: list[float]) -> tuple[dict, bool]:
    """Resta del largo la esquina que otro tramo ya cubre (L con cotas exteriores).
    `menos` es una lista de cotas leídas. El resultado queda para verificar."""
    nums = []
    for p in menos if isinstance(menos, list) else []:
        v = _num_or_none(p)
        m = _match(v, cotas) if v is not None else None
        if m is None:
            return field, False
        nums.append(m)
    if not nums or len(nums) > 2 or field.get("valor") is None:
        return field, False
    valor = round(field["valor"] - sum(nums), 3)
    if valor <= 0:
        return field, False
    resta = " + ".join(f"{n:.2f}" for n in nums)
    return {
        "opus": None, "sonnet": None, "valor": valor, "status": "UNANCHORED",
        "unanchored_reason": (
            f"Cota exterior {field['valor']:.2f} menos {resta} de la esquina que ya cubre "
            f"el otro tramo = {valor:.2f}: verificá que la esquina no se cuente dos veces"
        ),
    }, True


def _num_or_none(raw) -> float | None:
    try:
        return float(str(raw).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _empty(reason: str) -> dict:
    return {"opus": None, "sonnet": None, "valor": None, "status": "DUDOSO", "reason": reason}


def _pata_con_solo_la_profundidad(largo: dict, ancho: dict, es_suma: bool, tramos_mesada,
                                  cotas: list[float]) -> tuple[dict, dict, bool]:
    """Una pata sin cota propia que viene con el largo = la profundidad de las otras patas y sin
    ancho (caso Silvina: «55 × 0») es la profundidad puesta en el lugar del largo: se invierte,
    así el largo queda en blanco (a cargar a mano) en vez de inventar un largo que es un ancho."""
    if es_suma or largo.get("valor") is None or ancho.get("valor") is not None:
        return largo, ancho, False
    hermanos = []
    for h in tramos_mesada if isinstance(tramos_mesada, list) else []:
        if isinstance(h, dict):
            v = _field(h.get("ancho"), cotas)[0].get("valor")
            if v is not None and h.get("largo"):
                hermanos.append(v)
    if not any(abs(largo["valor"] - v) <= EPS for v in hermanos):
        return largo, ancho, False
    return _empty("Falta la cota del largo de esta pata en el plano"), largo, True


COMPLETE_TOLERANCE_PCT = 3.0
MAX_MISSING_LEG_ANCHO_M = 1.2


def complete_missing_leg(tramos: list[tuple[float, float]], area: float, cotas: list[float]):
    """Si los tramos de una mesada no llegan a su superficie impresa, busca la
    pata que falta: (largo, ancho, partes) tal que largo × ancho ≈ lo que falta,
    con el largo = una cota o la suma de dos cotas seguidas. Solo usa cotas leídas.
    Devuelve None si no hay faltante o no hay una única mejor opción clara."""
    have = sum(l * a for l, a in tramos)
    residual = area - have
    if residual <= 0 or residual < area * COMPLETE_TOLERANCE_PCT / 100:
        return None
    lengths = [((c,), c) for c in cotas]
    for i, a in enumerate(cotas):
        for b in cotas[i + 1:]:
            lengths.append(((a, b), round(a + b, 3)))
    anchos_pref = {round(a, 2) for _, a in tramos}
    best = None
    for parts, length in lengths:
        for ancho in cotas:
            if ancho > MAX_MISSING_LEG_ANCHO_M or length < ancho * 0.5:
                continue
            err = abs(length * ancho - residual) / residual * 100
            if err > COMPLETE_TOLERANCE_PCT:
                continue
            score = (err + (0 if round(ancho, 2) in anchos_pref else 5) + 0.2 * (len(parts) - 1))
            if best is None or score < best[0]:
                best = (score, length, ancho, parts)
    if best is None:
        return None
    return best[1], best[2], best[3]


EXTRA_TIPOS = {"zocalo": "zocalo", "zócalo": "zocalo", "alzada": "alzada",
               "faldon": "faldon", "faldón": "faldon", "frentin": "faldon", "frentín": "faldon"}


def _alto_faldon_defecto() -> float:
    """Alto del faldón cuando el plano no lo escribe: regla del taller (11/12/2026), editable en
    /configuracion (measurements.default_faldon_height); 5 cm estándar en cocina."""
    from app.core.company_config import get as _cfg
    return float(_cfg("measurements.default_faldon_height", 0.05))


def _alto_zocalo_defecto() -> float:
    """Alto del zócalo cuando el plano no lo escribe: regla de negocio editable en /configuracion
    (measurements.default_zocalo_height), 5 cm si no está cargada."""
    from app.core.company_config import get as _cfg
    return float(_cfg("measurements.default_zocalo_height", 0.05))


MAX_EXTRA_ALTO_M = 1.2
# Un recuadro rotulado "revestimiento" (similmadera, etc.) NO es piedra: si la IA lo agrega como
# faldón "alto" (0,78 m) se descarta. Un lateral/pata de isla (alto ≈ altura de mesada) sí se conserva.
MAX_FALDON_ALTO_M = 0.30
_NO_PIEDRA_RE = re.compile(r"revestimiento|s[ií]mil\s*madera", re.I)
# Un "zócalo" de 10 cm o menos de largo es la cota del espesor (0,05) leída como largo; uno más largo (ej. 0,25 m en un baño) se conserva.
MAX_ZOCALO_ESPESOR_M = 0.10
_LADO_PIEDRA_RE = re.compile(r"lateral|pata|costado", re.I)


def hay_revestimiento(notas: list[str] | None) -> bool:
    return any(_NO_PIEDRA_RE.search(str(n)) for n in notas or [])
_MEDIDA_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\b", re.IGNORECASE)


def alturas_de_notas(notas: list[str] | None) -> list[float]:
    """Números escritos en los textos del plano, en metros ("0,10" → 0.10,
    "7 cm" → 0.07, "70 mm" → 0.07). Sin unidad se asume metros si lleva decimales
    y centímetros si es entero chico (ej. "Zócalo 7")."""
    out: list[float] = []
    for n in notas or []:
        for m in _MEDIDA_RE.finditer(str(n)):
            raw = m.group(1).replace(",", ".")
            try:
                v = float(raw)
            except ValueError:
                continue
            unit = (m.group(2) or "").lower()
            if unit == "mm":
                v /= 1000
            elif unit == "cm" or (not unit and "." not in raw and v >= 1):
                v /= 100
            if 0.01 <= v <= MAX_EXTRA_ALTO_M and round(v, 3) not in out:
                out.append(round(v, 3))
    return out


MAX_ALTO_NO_LEIDO_M = {"zocalo": 0.30, "faldon": 0.30, "alzada": 1.2}


def _alto_extra(raw, cotas: list[float], altos_notas: list[float],
                tipo: str = "alzada") -> tuple[float | None, bool]:
    """(alto, figura_en_lo_leído). Un alto plausible que no figura entre las cotas ni
    los textos se conserva (el extra igual va a VERIFICAR) pero se avisa."""
    v = _num_or_none(raw)
    if v is None:
        return None, False
    for c in [*cotas, *altos_notas]:
        if abs(c - v) <= EPS:
            return round(c, 3), True
    if 0.01 <= v <= MAX_ALTO_NO_LEIDO_M.get(tipo, 0.30):
        return round(v, 3), False
    return None, False


def _round2(x: float) -> float:
    return float(f"{x + 1e-9:.2f}")


MAX_ZOCALO_ALTO_M = 0.15
_PALABRAS_TIPO = {"zocalo": ("zocalo", "zócalo"), "alzada": ("alzada",),
                  "faldon": ("faldon", "faldón", "frentin", "frentín", "lateral")}


def _respaldado_por_texto(tipo: str, textos: list[str] | None) -> bool:
    """¿Algún texto del plano nombra este tipo de extra? Sin texto transcripto no
    se puede respaldar, así que el extra no entra. Una "alzada" también vale si el
    plano nombra un zócalo (se reclasifica por el alto)."""
    tipos = {tipo, "zocalo"} if tipo == "alzada" else {tipo}
    bajo = " ".join(textos or []).lower()
    return any(p in bajo for t in tipos for p in _PALABRAS_TIPO[t])


_LADO_TRASERO_RE = re.compile(r"trasero|fondo|pared|atr[aá]s", re.I)
_LADO_CABECERA_RE = re.compile(r"cabecera|lateral|costado|extremo|retorno|punta", re.I)
_LADO_FRENTE_RE = re.compile(r"frente|delantero|paso|libre", re.I)
MAX_ZOCALOS_POR_CLASE = {"trasero": 1, "cabecera": 2}


def clase_de_lado(lado: str) -> str:
    """Lado de un zócalo respecto de su tramo: «trasero» (lado largo contra la pared),
    «cabecera» (lado corto) o «frente» (lado libre: no lleva zócalo)."""
    t = (lado or "").strip().lower()
    if t in ("trasero", "cabecera", "frente"):
        return t
    if _LADO_CABECERA_RE.search(t):
        return "cabecera"
    if _LADO_TRASERO_RE.search(t):
        return "trasero"
    if _LADO_FRENTE_RE.search(t):
        return "frente"
    return "trasero"


def largo_de_lado(tramo: dict, clase: str) -> float | None:
    """El largo de un zócalo sale del tramo, no de una cota: el trasero mide el largo del
    tramo (más la esquina si el tramo es la segunda pata de una L) y la cabecera, su ancho."""
    if clase == "trasero":
        largo = (tramo.get("largo_m") or {}).get("valor")
        return round(largo + (tramo.get("_esquina_m") or 0), 3) if largo else None
    return (tramo.get("ancho_m") or {}).get("valor")


def build_extras(extras, cotas: list[float], altos_notas: list[float], tramos: list[dict],
                 ambiguedades: list[str], sin_piedra: bool = False,
                 textos_plano: list[str] | None = None) -> None:
    """Agrega zócalos, alzadas y faldones al tramo que corresponda. Todo lo que
    lee la IA entra UNANCHORED (se muestra VERIFICAR): el origen es el dibujo y
    el operador lo contrasta. Un largo o alto que no figura en lo leído se descarta."""
    from app.modules.quote_engine import taller_rules as _tr
    _taller_modo = _tr.modo()
    vistos: set = set()
    for e in extras if isinstance(extras, list) else []:
        if not isinstance(e, dict) or not tramos:
            continue
        tipo = EXTRA_TIPOS.get(str(e.get("tipo") or "").strip().lower())
        if not tipo:
            continue
        # Un zócalo dibujado como barra fina entra aunque ningún texto lo nombre (regla de Javi 03/12:
        # 5 cm por defecto, VERIFICAR). Alzadas y faldones siguen necesitando un texto del plano.
        if tipo != "zocalo" and not _respaldado_por_texto(tipo, textos_plano):
            ambiguedades.append(
                f"Se descartó un {tipo}: ningún texto del plano lo nombra (el modelo lo infirió del dibujo)")
            continue
        idx = e.get("tramo")
        try:
            idx = int(idx) - 1
        except (TypeError, ValueError):
            idx = 0
        tramo = tramos[idx] if 0 <= idx < len(tramos) else tramos[0]
        lado = re.sub(r"\s+", " ", str(e.get("lado") or "")).strip()[:40] or (
            "frente" if tipo == "faldon" else "trasero")
        clase = clase_de_lado(lado) if tipo == "zocalo" else None
        if clase == "frente":
            ambiguedades.append(
                f"{tramo['descripcion']}: se descartó un zócalo en el frente (lado libre, no va contra la pared)")
            continue
        if tipo == "zocalo":
            usados = sum(1 for z in tramo["zocalos"] if z.get("_clase") == clase)
            if usados >= MAX_ZOCALOS_POR_CLASE[clase]:
                ambiguedades.append(f"{tramo['descripcion']}: se descartó un zócalo {lado} repetido")
                continue
            ml_geo = largo_de_lado(tramo, clase)
            largo, es_suma = ({"valor": ml_geo}, False)
        else:
            largo, es_suma = _field(e.get("largo"), cotas)
        ml = largo.get("valor")
        sin_largo = not ml and tipo == "zocalo"
        if sin_largo:
            ml, es_suma = 0.0, False  # detectado pero sin cota: entra en 0 para completarlo a mano
        elif not ml:
            ambiguedades.append(f"El plano nombra un {tipo} pero no se pudo leer su largo: cargalo a mano")
            continue
        if tipo == "zocalo" and not sin_largo and ml <= MAX_ZOCALO_ESPESOR_M:
            ambiguedades.append(
                f"Se descartó un zócalo de {ml:.2f} m: es del tamaño de un espesor, parece la cota del espesor leída como largo")
            continue
        alto, alto_leido = _alto_extra(e.get("alto"), cotas, altos_notas, tipo)
        alto_por_defecto = False
        reclasificado = False
        if tipo == "alzada" and alto is not None and alto <= MAX_ZOCALO_ALTO_M:
            tipo, reclasificado = "zocalo", True  # una "alzada" de 7 cm de alto es un zócalo
        nota_alto = "" if alto is None or alto_leido else "; el alto no figura entre las medidas leídas"
        if alto is None and tipo == "faldon" and _taller_modo != "off":
            _usar = _alto_faldon_defecto()
            if _taller_modo == "enforce":
                alto = _usar
                alto_por_defecto = True
                nota_alto = f"; alto no escrito en el plano, se usó {alto:.2f} m por defecto (parámetro de faldón)"
            else:
                logging.warning(f"[taller-sombra] faldón de {ml:.2f} m sin alto: se habría usado {_usar:.2f} m por defecto")
        if alto is None:
            if tipo != "zocalo":
                ambiguedades.append(f"El plano nombra {tipo} de {ml:.2f} m pero no se pudo leer su alto: cargalo a mano")
                continue
            alto = _alto_zocalo_defecto()
            alto_por_defecto = True
            nota_alto = f"; alto no escrito en el plano, se usó {alto:.2f} m por defecto"
        if sin_piedra and tipo == "faldon" and alto > MAX_FALDON_ALTO_M and not _LADO_PIEDRA_RE.search(lado):
            ambiguedades.append(
                f"Se descartó un faldón de {ml:.2f} × {alto:.2f} m: el plano nombra un revestimiento "
                "(no es piedra). Si en realidad es una pieza, cargala a mano")
            continue
        suma = " (suma de cotas seguidas)" if es_suma else ""
        clave = (tipo, ml, alto, lado.lower(), id(tramo))
        if clave in vistos:
            continue
        vistos.add(clave)
        if reclasificado:
            nota_alto += "; el modelo la llamó alzada pero su alto es de zócalo"
        if sin_largo:
            reason = (f"Zócalo dibujado en el plano sin cota de largo: completá el largo ({alto:.2f} m de alto"
                      f"{nota_alto})")
        elif clase:
            medida = "largo del tramo" + (" más la esquina" if clase == "trasero" and tramo.get("_esquina_m") else "")
            reason = (f"Zócalo dibujado en el plano ({clase}): {ml:.2f} m = {medida if clase == 'trasero' else 'ancho del tramo'}"
                      f" × {alto:.2f} m{nota_alto}. Verificalo contra el plano")
        else:
            reason = f"Leído por IA del plano: {ml:.2f} m × {alto:.2f} m{suma}{nota_alto}. Verificalo contra el plano"
        item = {
            "lado": lado, "ml": ml, "alto_m": alto, "m2": _round2(ml * alto), "quantity": 1,
            "status": "UNANCHORED", "unanchored_reason": reason, "origen": "IA_PLANO",
        }
        if alto_por_defecto:
            item["alto_por_defecto"] = True
        if tipo == "faldon":
            tramo["frentin"].append(item)
        else:
            item.update({"tipo": tipo, "opus_ml": None, "sonnet_ml": None})
            if clase:
                item["_clase"] = clase
            tramo["zocalos"].append(item)
        if sin_largo:
            ambiguedades.append(f"{tramo['descripcion']}: zócalo {lado} dibujado sin cota de largo, completalo a mano")
        else:
            ambiguedades.append(f"{tramo['descripcion']}: {tipo} {ml:.2f} × {alto:.2f} m leído del plano")


def _esquina_por_cotas(propios: list[dict], cotas: list[float]) -> None:
    """Una L se puede escribir de dos maneras igual de válidas: la segunda pata con el largo
    «de pared a pared» (más la esquina, vía `menos`) o con el largo que queda libre. El zócalo
    trasero cambia según cuál eligió el modelo. Si el largo de una pata (que no es la primera)
    más el ancho de otra pata da una cota del plano, ese largo ya era el de la pared sin la
    esquina: se la sumamos al zócalo trasero, igual que si el modelo hubiera usado `menos`."""
    if len(propios) < 2:
        return
    for j, t in enumerate(propios):
        if j == 0 or t.get("_esquina_m"):
            continue
        largo = (t.get("largo_m") or {}).get("valor")
        if not largo:
            continue
        for k, o in enumerate(propios):
            ancho = (o.get("ancho_m") or {}).get("valor")
            if k == j or not ancho:
                continue
            if any(abs(largo + ancho - c) <= 0.006 for c in cotas):
                t["_esquina_m"] = round(ancho, 3)
                t["_esquina_auto"] = True
                break


def _sin_cabecera_duplicada(propios: list[dict]) -> None:
    """La esquina que `_esquina_por_cotas` le suma al zócalo trasero de una pata ya está cubierta:
    si el primer tramo además trae un zócalo de cabecera de ese mismo largo, es la misma pared
    contada dos veces. Se saca (uno solo por esquina)."""
    for t in propios[1:]:
        if not t.get("_esquina_auto"):
            continue
        esquina = t["_esquina_m"]
        zs = propios[0].get("zocalos") or []
        for z in zs:
            if z.get("_clase") == "cabecera" and abs((z.get("ml") or 0) - esquina) <= 0.006:
                zs.remove(z)
                break


def build_dual_result(data: dict, cotas: list[float], areas: list[float] | None = None,
                      notas: list[str] | None = None) -> dict | None:
    """JSON del modelo → dual_read_result con el schema del lector multi-crop,
    o None si no armó ninguna pieza."""
    from app.modules.quote_engine import taller_rules as _tr
    _modo_taller = _tr.modo()
    tramos = []
    altos_notas = alturas_de_notas(notas)
    sin_piedra = hay_revestimiento(notas)
    textos_plano = [str(n) for n in (notas or [])]
    notas = []
    for i, mesada in enumerate((data or {}).get("mesadas") or [], start=1):
        if not isinstance(mesada, dict):
            continue
        nombre = str(mesada.get("nombre") or f"Mesada {i}")[:40]
        pileta = bool(mesada.get("con_pileta"))
        if _modo_taller != "off":
            _tr.registrar(_tr.pata_por_suma(mesada, aplicar=_modo_taller == "enforce"), _modo_taller == "enforce")
        mesada_vals: list[tuple[float, float]] = []
        pata_en_blanco = False
        first_tramo_idx = len(tramos)
        for j, t in enumerate(mesada.get("tramos") or [], start=1):
            if not isinstance(t, dict):
                continue
            largo, suma_l = _field(t.get("largo"), cotas)
            ancho, suma_a = _field(t.get("ancho"), cotas)
            largo_antes = largo.get("valor")
            largo, resta_l = _apply_menos(largo, t.get("menos"), cotas)
            suma_l = suma_l or resta_l
            largo, ancho, invertido = _pata_con_solo_la_profundidad(
                largo, ancho, suma_l or suma_a, mesada.get("tramos"), cotas)
            n_tramos = len(mesada.get("tramos") or [])
            desc = nombre + (f" — tramo {j}" if n_tramos > 1 else "")
            if pileta and j == 1:
                desc += " (con pileta)"
            tramo = {
                "id": f"t{len(tramos) + 1}",
                "descripcion": desc,
                "largo_m": largo, "ancho_m": ancho,
                "m2": {"opus": None, "sonnet": None,
                       "valor": round(largo["valor"] * ancho["valor"], 3)
                       if largo["valor"] and ancho["valor"] else None,
                       "status": "CONFIRMADO"},
                "zocalos": [], "frentin": [], "regrueso": [],
                "features": {"touches_wall": True, "sink_simple": pileta and j == 1},
                "suggested_candidates": [],
            }
            if resta_l and largo_antes and largo.get("valor"):
                tramo["_esquina_m"] = round(largo_antes - largo["valor"], 3)
            if invertido:
                notas.append(
                    f"{desc}: la única medida leída ({ancho['valor']:.2f} m) es la profundidad de las otras "
                    "patas, no el largo: queda el largo en blanco")
            if largo["valor"] is None or ancho["valor"] is None:
                pata_en_blanco = True
                faltante = "largo" if largo["valor"] is None else "ancho"
                esquina = ""
                if faltante == "largo" and j > 1 and ancho["valor"] and mesada_vals:
                    esquina = (f" sin la esquina: el tramo 1 ya cubre esos {mesada_vals[0][1]:.2f} m "
                               "(si medís por afuera, restáselos)")
                notas.append(f"{desc}: falta la cota del {faltante} en el plano, cargala a mano{esquina}")
            if suma_l or suma_a:
                notas.append(f"{desc}: medida armada sumando cotas del plano")
            tramos.append(tramo)
            if tramo["largo_m"]["valor"] and tramo["ancho_m"]["valor"]:
                mesada_vals.append((tramo["largo_m"]["valor"], tramo["ancho_m"]["valor"]))
        area = _num_or_none(mesada.get("superficie_impresa_m2"))
        if (area and areas and any(abs(area - a) <= 0.015 for a in areas) and mesada_vals
                and not pata_en_blanco):
            found = complete_missing_leg(mesada_vals, area, cotas)
            if found:
                length, ancho, parts = found
                suma = " + ".join(f"{c:.2f}" for c in parts)
                tramos.append({
                    "id": f"t{len(tramos) + 1}",
                    "descripcion": f"{nombre} — tramo {len(mesada_vals) + 1}",
                    "largo_m": {"opus": None, "sonnet": None, "valor": round(length, 3),
                                "status": "UNANCHORED",
                                "unanchored_reason": (
                                    f"Pata agregada para completar los {area:.2f} m² del plano "
                                    f"(largo {suma}): verificala"
                                )},
                    "ancho_m": {"opus": None, "sonnet": None, "valor": ancho, "status": "CONFIRMADO"},
                    "m2": {"opus": None, "sonnet": None, "valor": round(length * ancho, 3), "status": "CONFIRMADO"},
                    "zocalos": [], "frentin": [], "regrueso": [],
                    "features": {"touches_wall": True, "sink_simple": False},
                    "suggested_candidates": [],
                })
                notas.append(f"{nombre}: se agregó una pata para completar los m² impresos")
        _esquina_por_cotas(tramos[first_tramo_idx:], cotas)
        build_extras(mesada.get("extras"), cotas, altos_notas, tramos[first_tramo_idx:], notas, sin_piedra,
                     textos_plano)
        _sin_cabecera_duplicada(tramos[first_tramo_idx:])
        if _modo_taller != "off":
            _tr.registrar(_tr.alzada_resta_zocalo(tramos[first_tramo_idx:], aplicar=_modo_taller == "enforce"),
                          _modo_taller == "enforce")
        propios = tramos[first_tramo_idx:]
        n_zoc = sum(len(t["zocalos"]) for t in propios)
        if len(propios) >= 2 and n_zoc == 1:
            notas.append(
                f"{nombre}: es una L con un solo zócalo leído; si el plano dibuja barra en otros lados "
                "contra pared (fondo de cada brazo, retorno), faltan zócalos: revisalos a mano")
    if not tramos:
        return None
    from app.modules.quote_engine.cotas_extractor import PREFIJO_APOYO
    apoyos = [t[len(PREFIJO_APOYO):] for t in textos_plano if t.startswith(PREFIJO_APOYO)]
    n_mesadas = len({t["descripcion"].split(" — tramo")[0].replace(" (con pileta)", "") for t in tramos})
    if len(apoyos) >= 2 and n_mesadas < len(apoyos):
        notas.append(
            f"El plano rotula {len(apoyos)} tipos de apoyo ({'; '.join(apoyos)}) pero se armó "
            f"{'una sola mesada' if n_mesadas == 1 else f'{n_mesadas} mesadas'}: puede faltar una mesada, revisá el plano")
    finas = cotas_barra_fina(cotas)
    if finas and not any(t["zocalos"] or t["frentin"] for t in tramos):
        notas.append(
            f"El plano trae cotas de {', '.join(f'{c:.2f}' for c in finas)} m que suelen ser el espesor de "
            "zócalos dibujados como barra fina, y no se pudo armar ninguno: revisá el plano y cargalos a mano")
    return {
        "sectores": [{
            "id": "sector_cocina", "tipo": "cocina", "tramos": tramos,
            "ambiguedades": [{"tipo": "REVISION", "texto": n} for n in notas],
        }],
        "requires_human_review": True,
        "conflict_fields": [],
        "source": "SCANNED_PIECES",
        "view_type": "planta",
        "view_type_reason": "piezas armadas desde cotas transcriptas",
        "m2_warning": None,
    }


def parse_json_object(text: str) -> dict:
    """El JSON del modelo, aunque venga entre ``` o con texto antes o después.
    Toma el primer objeto {...} balanceado; si no hay ninguno, falla como json.loads."""
    s = re.sub(r"^```(?:json)?\s*", "", (text or "").strip())
    s = re.sub(r"\s*```$", "", s)
    start = s.find("{")
    if start == -1:
        return json.loads(s)
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(s[start:i + 1])
    return json.loads(s[start:])


def params_de_modelo(model: str) -> dict:
    """Los modelos 4.x aceptan temperature=0. Los 5.x la rechazan (400) y piensan antes
    de responder: necesitan margen de max_tokens o el pensamiento se come el JSON."""
    if re.search(r"-4-\d", model) or re.search(r"-3-", model):
        return {"model": model, "max_tokens": 2000, "temperature": 0}
    return {"model": model, "max_tokens": 16000}


async def propose_pieces(image_bytes: bytes, cotas: list[float], areas: list[float],
                         brief_text: str = "", model: str | None = None,
                         debug: dict | None = None, notas: list[str] | None = None) -> dict | None:
    """Pide el armado de piezas y lo valida. None ante cualquier falla.
    `debug` (opcional) recibe lo que respondió el modelo o el error, para diagnóstico."""
    text = ""
    response = None
    try:
        import anthropic
        from app.core.config import settings

        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        prompt = _PROMPT.format(
            cotas=", ".join(f"{c:.2f}" for c in cotas),
            areas=", ".join(f"{a:.2f}" for a in areas) or "(ninguna)",
            notas=" | ".join(notas or []) or "(ninguno)",
            finas=hint_barras_finas(cotas) + hint_zocalos_rotulados(notas),
        )
        from app.modules.quote_engine import taller_rules
        if taller_rules.modo() == "enforce":
            prompt += taller_rules.PROMPT_EXTRA
        if brief_text and brief_text.strip():
            prompt += f"\n\nTexto del operador junto al plano:\n{brief_text.strip()[:800]}"
        response = await asyncio.wait_for(
            client.messages.create(
                **params_de_modelo(model or settings.PLANOS_MODEL),
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": "image/jpeg",
                        "data": base64.b64encode(image_bytes).decode(),
                    }},
                    {"type": "text", "text": prompt},
                ]}],
            ),
            timeout=TIMEOUT_SECONDS,
        )
        await registrar_uso(None, model or settings.PLANOS_MODEL, getattr(response, "usage", None), "lectura_plano")
        text = "".join(b.text or "" for b in response.content if b.type == "text").strip()
        data = parse_json_object(text)
        if debug is not None:
            debug["respuesta"] = data
        result = build_dual_result(data, cotas, areas, notas)
        if result and lectura_fallas.cortada(response):
            lectura_fallas.marcar_dudoso(result)
            lectura_fallas.avisar(result, "La lectura del plano llegó cortada: pueden faltar piezas. Comparalas con el plano.")
        return result
    except Exception as e:  # noqa: BLE001 — no fatal: se usa el lector de siempre
        logger.warning(f"[scanned-pieces] falló ({type(e).__name__}): {e}")
        if debug is not None:
            debug["error"] = (lectura_fallas.CORTADA if lectura_fallas.cortada(response)
                              else f"{type(e).__name__}: {e}"[:300])
            if text:
                debug["texto_del_modelo"] = text[:400]
        return None


def acceptable(result: dict | None, areas: list[float]) -> bool:
    """¿Sirve el armado? Con m² impresos, no debe alejarse más de 25 % del total."""
    if not result:
        return False
    if not areas:
        return True
    from app.modules.quote_engine.vision_cotas import area_check

    check = area_check({"plan_areas_m2": areas, **result})
    return bool(check) and check["diff_pct"] <= MAX_FALLBACK_DIFF_PCT
