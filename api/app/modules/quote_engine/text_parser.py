"""Parse free-text measurements into structured pieces using Claude.

Used by /v1/quote when the web chatbot sends notes with measurements
instead of pre-structured pieces[].
"""

import json
import re
import logging
import anthropic

from app.core.modelos import params_de_llamada, texto_de
from app.core.config import settings
# PR #409 — política de redondeo unificada con calculator. Antes
# usábamos `round()` (banker's: 0.155 → 0.15), ahora `_round_half_up`
# (0.155 → 0.16) para alinear con `calculator._round_half_up`. Patrón
# universal en el despiece textual:
#   m²/u  = round_half_up(largo × prof, 2)
#   m²    = round_half_up(m²/u × quantity, 2)
# Garantiza que backend / frontend / Paso 2 coinciden al peso.
from app.modules.quote_engine.calculator import _round_half_up

from app.modules.usage.registro import registrar_uso

logger = logging.getLogger(__name__)

from app.core.company_config import get as _cfg

def _parse_system() -> str:
    depth = _cfg("measurements.default_depth", 0.60)
    zocalo = _cfg("measurements.default_zocalo_height", 0.05)
    # Sub-PR 22.3 · drift cosmético cerrado · ejemplos del prompt interpolan
    # config en lugar de hardcodear "5cm". Si el operador cambia
    # default_zocalo_height vía /configuracion el ejemplo se actualiza.
    zocalo_cm = int(round(zocalo * 100))
    return f"""Sos un parser de medidas para una marmolería.
Recibís texto libre con medidas de un trabajo y devolvés JSON estructurado.

Reglas de medidas:
- NUNCA inventes una medida. Una pieza que el texto nombra sin medidas (ej. «vanitory» a secas) NO va en `pieces`.
- Todo en METROS (convertir cm a m: 60cm = 0.60m, {zocalo_cm}cm = {zocalo}m)
- Mesada: largo × prof. La prof sale del texto; si el texto no la dice, omitila (la completa el sistema con {depth}m)
- Zócalo: largo × alto (alto default: {zocalo}m si no dice)
- Alza: largo × alto
- Frentín: largo × alto (generalmente 0.02m o 0.03m)
- Si dice "zócalo atrás {zocalo_cm}cm" en una mesada de 2m → zócalo largo=2.0, alto={zocalo}
- Faldón: pieza vertical del borde frontal (dice "faldón", "FALDON" o "frentín"). NO es un
  zócalo aunque tenga largo × alto: devolvelo con `"tipo": "faldon"`, `largo` (ml) y `alto`.
  Los zócalos van SIN `tipo`.
- Pata de isla ("pata", "patas", "lateral que baja", "2 patas de 1,00 x 0,90"): es una pieza de piedra que
  baja al piso. Su medida es ancho × alto (ej: 1,00 x 0,90 → largo=1.0, prof=0.90) y suma al m². Devolvela
  como pieza de `pieces` con `"description": "Pata de isla"` y su `quantity`. NO es faldón, NO es zócalo y NO
  lleva `tipo`. Nunca cuentes los lados donde van las patas como faldón.
- Regrueso ("regrueso", "REGRUESO frente 6,50 ml"): NO es un faldón ni una pieza: es un servicio que
  se cobra por metro lineal. No lo incluyas en `pieces`.

Cantidad (`quantity`) — PR #405:
- Por DEFECTO `quantity=1` (cocinas particulares, una mesada por pieza).
- Si el texto declara cantidad multiplicada explícita ("× 24", "×2",
  "(×N)", "×24 unidades", "= 27.60 m²" cuando dice "1.15 m²/u × 24"),
  extraer ese N como `quantity` entero ≥1.
- El zócalo de una pieza con `quantity=N` también lleva `quantity=N`
  (24 mesadas → 24 zócalos). NO inventar zócalos extra; solo replicar
  la cantidad de la mesada padre.
- NO multiplicar `largo`/`prof`/`alto`. Esos quedan por unidad.
  El cálculo `m² total = largo × prof × quantity` lo hace el calculator
  downstream — vos solo extraés la cantidad como número aparte.

Material por pieza (`material`) — SOLO cuando hay más de un material:
- Si el texto asigna materiales distintos a piezas distintas (ej: "parrilla en Negro
  Brasil Leather: ... aparte, en Negro Brasil Extra: ..."), poné en CADA pieza, zócalos
  incluidos, el nombre del material que le corresponde.
- Si hay un solo material, NO incluyas el campo `material`.

Ambiente por pieza (`ambiente`) — SOLO cuando el texto nombra más de un ambiente:
- Poné en CADA pieza, zócalos incluidos, el ambiente al que pertenece tal como lo dice el texto
  ("cocina", "isla", "baño", "vanitory", "lavadero", "quincho"). La isla y la barra van con la cocina,
  el vanitory con el baño. Si el texto habla de un solo ambiente, NO incluyas el campo `ambiente`.

Detectar también:
- pileta: "Johnson" o "johnson" → "empotrada_johnson", "empotrada" o "bajo mesada" → "empotrada_cliente", "apoyo" → "apoyo"
- anafe: si menciona anafe/hornalla → true
- colocacion: true por default, false si dice "sin colocación"
- frentin: si menciona frentín → true

Respondé SOLO con JSON válido, sin markdown ni explicaciones:
{{
  "pieces": [
    {{"description": "M1 mesada", "largo": 1.92, "prof": 0.62, "quantity": 24}},
    {{"description": "M1 zócalo atrás", "largo": 1.92, "alto": 0.10, "quantity": 24}},
    {{"description": "M1 faldón frente", "largo": 1.92, "alto": 0.25, "tipo": "faldon", "quantity": 24}},
    {{"description": "M2 mesada", "largo": 1.70, "prof": 0.55, "quantity": 1}}
  ],
  "pileta": "empotrada_johnson" | "empotrada_cliente" | "apoyo" | null,
  "anafe": false,
  "colocacion": true,
  "frentin": false
}}"""

PARSE_SYSTEM = _parse_system()


_INTENTOS_LECTURA = 3
_AVISO_REINTENTO = (
    "\n\n(Intento anterior sin resultado: devolvé SOLO el objeto JSON, sin texto antes ni después, y extraé TODAS las "
    "piezas con medida que aparezcan en el texto.)"
)


def texto_trae_medidas(notes: str) -> bool:
    """¿El texto dice alguna medida («2,60 x 0,60», «60 cm», «3 metros», «dos metros sesenta»)? Sin una, el modelo no
    tiene qué leer. Usa las mismas reglas que respaldan las piezas (`brief_measures`)."""
    from app.modules.quote_engine.brief_measures import brief_measures_m

    return bool(brief_measures_m(notes))


def _excluye_contexto() -> tuple[str, ...]:
    """Palabras que, justo antes de una medida, la vuelven un recorte y no una pieza (`contexto.parser_pares_no_pieza`)."""
    v = _cfg("contexto.parser_pares_no_pieza", None)
    return tuple(str(x).lower() for x in v) if isinstance(v, list) and v else ("bacha", "pileta", "johnson", "anafe", "hornalla")


def _recorte_max_m() -> float | None:
    """Lado máximo (m) de un recorte de bacha/anafe (`contexto.parser_recorte_max_m`): más grande es una mesada."""
    v = _cfg("contexto.parser_recorte_max_m", None)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def respaldar_piezas(parsed: dict, notes: str) -> dict:
    """Deja solo las piezas que el texto respalda. El modelo a veces inventa medidas aunque el texto traiga otras.

    - Mesada (tiene `prof`): su (largo, prof) tiene que ser un par «A x B» del texto (tolerancia 1 cm, un par lo usa una
      sola pieza). Si solo el largo está en el texto (una medida suelta), la profundidad la pone el código con
      `measurements.default_depth` y queda marcada como no confirmada (`prof_por_defecto`): nunca la del modelo.
    - Zócalo, alzada o faldón (tienen `alto`): su ml tiene que ser el largo de una mesada respaldada o una medida suelta del
      texto. El alto, el del texto; si no, el de la config marcado como por defecto (`alto_por_defecto`).
    Lo que no cumple se descarta. Las mesadas descartadas quedan en `sin_medida` (y en `_sin_respaldo`) para que el
    ambiente las pida como «falta la medida». Devuelve una copia: no toca `parsed`."""
    from app.modules.quote_engine.brief_measures import brief_medidas
    from app.modules.quote_engine.plan_anchor_validator import _matches_any

    pares, sueltas = brief_medidas(notes, _excluye_contexto(), _recorte_max_m())
    todos = [v for par in pares for v in par] + sueltas
    libres_p = list(pares)
    libres_s = list(sueltas)

    def _num(v) -> float | None:
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None

    def _usar_par(largo: float, prof: float) -> bool:
        for i, (a, b) in enumerate(libres_p):
            if (_matches_any(largo, [a]) and _matches_any(prof, [b])) or (_matches_any(largo, [b]) and _matches_any(prof, [a])):
                libres_p.pop(i)
                return True
        return False

    def _usar_suelta(v: float) -> bool:
        for i, x in enumerate(libres_s):
            if _matches_any(v, [x]):
                libres_s.pop(i)
                return True
        return False

    piezas = [dict(p) for p in parsed.get("pieces") or [] if isinstance(p, dict)]
    mantener: dict[int, dict] = {}
    descartadas: list[str] = []
    largos_ok: list[float] = []
    for i, p in enumerate(piezas):  # primero las mesadas: las demás piezas se apoyan en ellas
        largo, prof = _num(p.get("largo")), _num(p.get("prof"))
        if largo is None or prof is None:
            continue
        if _usar_par(largo, prof):
            mantener[i] = p
        elif _usar_suelta(largo):
            if not _usar_suelta(prof):
                p["prof"] = float(_cfg("measurements.default_depth", 0.60) or 0.60)
                p["prof_por_defecto"] = True
            mantener[i] = p
        else:
            descartadas.append(str(p.get("description") or "una pieza").strip())
            continue
        largos_ok.append(largo)
    altos = {"zocalo": "measurements.default_zocalo_height", "alzada": "measurements.default_alzada_height",
             "faldon": "measurements.default_faldon_height"}
    for i, p in enumerate(piezas):
        largo, alto = _num(p.get("largo")), _num(p.get("alto"))
        if i in mantener or alto is None or _num(p.get("prof")) is not None or largo is None:
            continue
        if not _matches_any(largo, largos_ok + sueltas):
            continue
        if not _matches_any(alto, todos):
            desc = str(p.get("description") or "").lower()
            tipo = "faldon" if is_faldon(p) else ("alzada" if "alzada" in desc else "zocalo")
            p["alto"] = float(_cfg(altos[tipo], 0.05) or 0.05)
            p["alto_por_defecto"] = True
        mantener[i] = p
    out = {**parsed, "pieces": [mantener[i] for i in sorted(mantener)]}
    if descartadas:
        out["sin_medida"] = list(dict.fromkeys([*(parsed.get("sin_medida") or []), *descartadas]))
        out["_sin_respaldo"] = descartadas
    return out


async def parse_measurements(notes: str, material: str, project: str = "") -> dict | None:
    """Lee las medidas del texto; reintenta si el modelo contestó algo inservible (JSON con texto de más, vacío,
    sin piezas). Es no determinístico: una sola llamada fallaba al azar y el presupuesto quedaba sin tarjeta."""
    for intento in range(_INTENTOS_LECTURA):
        res = await _parse_measurements_una_vez(notes, material, project, aviso=_AVISO_REINTENTO if intento else "")
        if res is not None:
            return res
        if not notes or not notes.strip():
            return None
        logger.warning(f"Lectura de medidas sin resultado (intento {intento + 1}/{_INTENTOS_LECTURA})")
    return None


def _json_del_texto(text: str):
    """Primer objeto JSON del texto (ignora ``` y cualquier cosa antes o después)."""
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text[:-3] if text.endswith("```") else text
    i = text.find("{")
    if i < 0:
        raise json.JSONDecodeError("sin objeto JSON", text, 0)
    obj, _ = json.JSONDecoder().raw_decode(text[i:])
    return obj


async def _parse_measurements_una_vez(notes: str, material: str, project: str = "", aviso: str = "") -> dict | None:
    """Una llamada al modelo. Devuelve dict con 'pieces' y parámetros, o None si no sirvió."""
    if not notes or not notes.strip():
        return None

    try:
        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)

        user_msg = f"Material: {material}\n"
        if project:
            user_msg += f"Proyecto: {project}\n"
        user_msg += f"\nTexto del cliente:\n{notes}" + aviso

        response = await client.messages.create(
            # PR #406 — bumpeado de 500 a 4000. Caso DYSCON (14 piezas
            # con quantity) excedía el budget viejo: el JSON salía
            # truncado a media key y rompía con `JSONDecodeError`. PR
            # #405 (quantity) no fue causa — solo destapó el límite, ya
            # estaba apretado para edificios. 4000 cubre ~80 piezas
            # típicas de edificio grande con holgura.
            # temperature=0 universal en pipeline determinístico
            # (lección #57 generalizada · sub-PR 22.3), si el modelo la acepta
            **params_de_llamada(settings.ANTHROPIC_MODEL, 4000),
            system=PARSE_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )

        await registrar_uso(None, settings.ANTHROPIC_MODEL, getattr(response, "usage", None), "texto")
        text = texto_de(response).strip()
        # PR #406 — capturar el motivo de stop para diagnosticar
        # truncamientos. `stop_reason="max_tokens"` significa que
        # Haiku se quedó sin presupuesto antes de cerrar el JSON.
        stop_reason = getattr(response, "stop_reason", None)

        parsed = _json_del_texto(text)

        # Validate minimum structure
        if not parsed.get("pieces") or not isinstance(parsed["pieces"], list):
            logger.warning(f"Parser returned no pieces: {text[:200]}")
            return None

        # Una pieza sin medida («el baño de arriba, después te paso la medida») no tira abajo todo el pedido:
        # se saca de la lectura, se avisa en la tarjeta (m2_warning) y el operador la agrega en el despiece.
        con_medida, sin_medida = [], []
        for p in parsed["pieces"]:
            if "largo" in p and isinstance(p["largo"], (int, float)) and not isinstance(p["largo"], bool):
                con_medida.append(p)
            else:
                logger.warning(f"Piece missing largo: {p}")
                sin_medida.append(str(p.get("description") or "una pieza").strip())
        if not con_medida:
            return None
        parsed["pieces"] = con_medida
        if sin_medida:
            parsed["sin_medida"] = sin_medida

        logger.info(f"Parsed {len(parsed['pieces'])} pieces from text ({len(notes)} chars)")
        return parsed

    except json.JSONDecodeError as e:
        # PR #406 — distinguir truncamiento por max_tokens del JSON
        # genuinamente roto. Si Haiku cortó por budget, el síntoma
        # downstream es que la card de contexto desaparece y el flow
        # cae al markdown plano del agente — el operador necesita
        # saber el motivo en logs sin tener que correlacionar.
        _stop = locals().get("stop_reason")
        _len = len(locals().get("text", ""))
        if _stop == "max_tokens":
            logger.error(
                f"Parser JSON truncated by max_tokens (output={_len} chars). "
                f"Bump max_tokens further or reduce input size. JSONDecodeError: {e}"
            )
        else:
            logger.error(
                f"Parser JSON decode error (stop_reason={_stop}, output={_len} chars): {e}"
            )
        return None
    except Exception as e:
        logger.error(f"Parser error: {e}")
        return None


def _field(valor: float) -> dict:
    """FieldValue shape usado por el componente DualReadResult."""
    return {"opus": None, "sonnet": None, "valor": valor, "status": "CONFIRMADO"}


def _field_por_defecto(valor: float) -> dict:
    """Una medida que no dijo el texto y puso el sistema (la profundidad de la config): no es CONFIRMADO, se marca VERIFICAR."""
    return {"opus": None, "sonnet": None, "valor": valor, "status": "UNANCHORED",
            "unanchored_reason": "El texto no dice la profundidad: se usó la de la configuración"}


def descontar_patas_del_faldon(pieces: list[dict]) -> list[dict]:
    """«faldón perimetral» en una isla con patas: los lados donde van las patas NO llevan faldón.

    El modelo reparte mal el perímetro (en una prueba dejó el faldón sobre los lados de 1,0 m donde iban las
    patas). Con patas + un faldón «perimetral», el código rearma los lados: los 4 de la tapa menos los que cubre
    cada pata (por largo), agrupados por medida. Un faldón que no dice «perimetral» queda como vino.
    """
    patas = [p for p in pieces if "pata" in str(p.get("description") or "").lower()]
    perim = [p for p in pieces if is_faldon(p) and "perimetr" in str(p.get("description") or "").lower()]
    if not patas or not perim:
        return pieces
    tapas = [
        p for p in pieces
        if p.get("prof") and p.get("largo") and p not in patas and not is_faldon(p)
        and "zocalo" not in str(p.get("description") or "").lower()
    ]
    if not tapas:
        return pieces
    tapa = max(tapas, key=lambda p: float(p["largo"]) * float(p["prof"]))
    L, P = round(float(tapa["largo"]), 2), round(float(tapa["prof"]), 2)
    lados = [L, L, P, P]
    for pt in patas:
        for _ in range(int(pt.get("quantity") or 1)):
            medida = round(float(pt.get("largo") or 0), 2)
            for i, lado in enumerate(lados):
                if abs(lado - medida) <= 0.02:
                    del lados[i]
                    break
    molde = perim[0]
    nuevos = []
    for medida in sorted(set(lados), reverse=True):
        nuevos.append({**molde, "largo": medida, "quantity": lados.count(medida)})
    out: list[dict] = []
    puesto = False
    for p in pieces:
        if p in perim:
            if not puesto:
                out.extend(nuevos)
                puesto = True
            continue
        out.append(p)
    return out


def is_faldon(p: dict) -> bool:
    """Un faldón/frentín (pieza vertical del borde) no es un zócalo aunque tenga largo × alto.

    Lo marca el modelo con `tipo`, pero el código también lo reconoce por la descripción.
    """
    desc0 = str(p.get("description") or "").lower()
    if "regrueso" in desc0:
        # El regrueso es otro servicio (MO por metro lineal): nunca es un faldón, aunque el modelo
        # lo haya marcado así (prueba 30/11: «regrueso frente 6,50 ml» salió como faldón de 650 x 2).
        return False
    if str(p.get("tipo") or "").lower() in ("faldon", "faldón", "frentin", "frentín"):
        return True
    desc = str(p.get("description") or "").lower()
    if "zócalo" in desc or "zocalo" in desc:
        return False
    return any(k in desc for k in ("faldon", "faldón", "frentin", "frentín"))


def _norm_material(m) -> str:
    return " ".join(str(m or "").lower().split())


def _same_material(a, b) -> bool:
    na, nb = _norm_material(a), _norm_material(b)
    return bool(na and nb and (na == nb or na in nb or nb in na))


def _es_material_nombrado(texto: object) -> bool:
    """¿Es un material con nombre (familia o algo que el catálogo reconoce con claridad)?"""
    from app.modules.quote_engine.material_resolver import FAMILIAS, resolver_material

    t = str(texto or "").strip()
    if not t:
        return False
    if any(w in FAMILIAS for w in resolver_tokens(t)):
        return True
    return bool(resolver_material(t)["confiable"])


def resolver_tokens(texto: str) -> list[str]:
    from app.modules.quote_engine.material_resolver import _tokens

    return _tokens(texto)


def split_by_material(pieces: list[dict], material: str | None) -> tuple[list[dict], list[dict]]:
    """Separa las piezas del material principal de las de otros materiales.

    El modelo etiqueta `material` en cada pieza solo si el texto nombra más de uno; el
    código decide. Este presupuesto calcula un único material, así que las piezas de
    otro material NO se mezclan (se calcularían con el precio equivocado): se devuelven
    aparte para avisarle al operador. Sin etiquetas, o con una sola, no cambia nada.
    """
    labels: list[str] = []
    for p in pieces:
        m = p.get("material")
        # «liso blancos», «algo claro»: es una descripción, no un material del catálogo. No cuenta como
        # otro material (sus piezas se quedan en este presupuesto en vez de perderse).
        if m and str(m).strip() and _es_material_nombrado(m) and not any(_same_material(m, l) for l in labels):
            labels.append(str(m).strip())
    if len(labels) < 2:
        return pieces, []
    primary = next((l for l in labels if _same_material(l, material)), labels[0])
    keep: list[dict] = []
    others: dict[str, list[dict]] = {}
    for p in pieces:
        m = p.get("material")
        if not m or not _es_material_nombrado(m) or _same_material(m, primary):
            keep.append(p)
            continue
        label = next(l for l in labels if _same_material(l, m))
        others.setdefault(label, []).append({
            "descripcion": p.get("description") or "",
            "largo": p.get("largo"),
            "prof": p.get("prof"),
            "alto": p.get("alto"),
            "quantity": p.get("quantity") or 1,
        })
    return keep, [{"material": k, "piezas": v} for k, v in others.items()]


def _sectores_por_ambiente(tramos: list[dict], m2_total_valor: float) -> list[dict]:
    """Un sector por ambiente (cocina, baño…), para que cada uno tenga su pileta, zócalo y anafe.

    Si el brief no dice ambientes (un solo ambiente), queda el sector único de siempre: «cocina».
    El ambiente se normaliza con los sinónimos de la config (`contexto.ambientes`)."""
    from app.modules.quote_engine.context_requirements import ambientes_config, normalizar_ambiente

    def _m2(ts: list[dict]) -> float:
        return round(sum(t["m2"]["valor"] for t in ts) + sum(z.get("m2", 0) for t in ts for z in t["zocalos"]), 2)

    def _por_nombre(t: dict) -> str | None:
        """Ambiente que dice el nombre de la pieza («Vanitory» → baño, «Mesada isla» → isla); None si no dice."""
        clave = normalizar_ambiente(t.get("descripcion") or t.get("description") or "")
        return clave if clave != "_otro" and (t.get("descripcion") or t.get("description")) else None

    if not any(t.get("_ambiente") for t in tramos):
        # Sin ambientes dichos por el modelo, manda el nombre de cada pieza: un vanitory no es una cocina.
        # Lo que no dice ambiente sigue al anterior; sin ningún nombre claro queda el sector único de siempre.
        nombres = [_por_nombre(t) for t in tramos]
        if not any(nombres):
            return [{"id": "sector_1", "tipo": "cocina", "tramos": tramos, "m2_total": _field(m2_total_valor),
                     "ambiguedades": [], "_manual": True}]
        for t, n in zip(tramos, nombres):
            t["_ambiente"] = n or ""
    grupos: dict[str, list[dict]] = {}
    ultimo = next((t["_ambiente"] for t in tramos if t.get("_ambiente")), "cocina")
    ultimo = normalizar_ambiente(ultimo)
    for t in tramos:
        clave = normalizar_ambiente(t.pop("_ambiente", None) or "") if t.get("_ambiente") else ultimo
        ultimo = clave
        grupos.setdefault(clave, []).append(t)
    cfg = ambientes_config()
    out = []
    for i, (clave, ts) in enumerate(grupos.items(), 1):
        out.append({"id": f"sector_{i}", "tipo": clave, "etiqueta": (cfg.get(clave) or {}).get("etiqueta") or clave.title(),
                    "tramos": ts, "m2_total": _field(_m2(ts)), "ambiguedades": [], "_manual": True})
    return out


def parsed_pieces_to_card(parsed: dict, material: str | None = None) -> dict | None:
    """Adapter: transforma el output de `parse_measurements()` a la misma
    shape que emite `_run_dual_read()` para que el frontend renderice la
    card editable igual que para un plano.

    - **Recalcula `m2`** siempre como `round(largo * ancho, 2)` (no confía
      en el parser para consistencia largo/ancho/m2).
    - Separa piezas de mesada (tienen `prof`) de zócalos (tienen `alto`).
      Los zócalos se asignan al último tramo de mesada previo.
    - Cada tramo queda `_manual=True` para que todos los fields sean
      editables desde la UI (el operador no confirma a ciegas).
    - `source="TEXT"` al top-level separa origen (texto) de reconciliación
      (que aquí no aplica — es fuente única). `_retry=True` oculta el
      botón "reintentar con Opus" (no hay plano para releer).

    Devuelve `None` si `parsed` no tiene al menos una mesada con `largo>0`
    (sin medidas válidas no tiene sentido emitir card — el flujo clásico
    pedirá medidas).
    """
    if not parsed or not isinstance(parsed.get("pieces"), list):
        return None

    tramos: list[dict] = []
    pending_zocalos: list[dict] = []
    pending_faldones: list[dict] = []
    parsed = {**parsed, "pieces": descontar_patas_del_faldon(parsed["pieces"])}
    pieces, otros_materiales = split_by_material(parsed["pieces"], material)
    for p in pieces:
        largo = p.get("largo")
        if not isinstance(largo, (int, float)) or largo <= 0:
            continue
        prof = p.get("prof")
        alto = p.get("alto")
        # PR #405 — cantidad multiplicada (default 1). El parser LLM la
        # extrae cuando ve "×24", "×2", etc. en el brief. Casos sin
        # quantity (cocina particular) quedan en 1 y no cambian.
        try:
            quantity = int(p.get("quantity") or 1)
        except (TypeError, ValueError):
            quantity = 1
        if quantity < 1:
            quantity = 1

        if prof is not None and isinstance(prof, (int, float)) and prof > 0:
            # Es una mesada. m2.valor = largo × prof × quantity (m² total
            # del tramo). Calculator downstream NO debe re-multiplicar:
            # se le pasa `quantity` separado y `largo/prof` por unidad.
            #
            # PR #409 — round_half_up sobre el unitario, después
            # multiplicar. Esto alinea con calculator (calculate_m2:717):
            # `m2_piece_2d = _round_half_up(raw_m2, 2); total += m2_piece_2d
            # × qty`. Ej M1: round_half_up(1.92×0.60, 2)=1.15 × 24 = 27.60.
            m2_per_unit = _round_half_up(largo * prof, 2)
            m2 = _round_half_up(m2_per_unit * quantity, 2)
            base_desc = p.get("description") or f"Mesada {len(tramos) + 1}"
            descripcion = f"{base_desc} (×{quantity})" if quantity > 1 else base_desc
            tramo = {
                "id": f"t{len(tramos) + 1}",
                "descripcion": descripcion,
                "largo_m": _field(largo),
                "ancho_m": _field_por_defecto(prof) if p.get("prof_por_defecto") else _field(prof),
                "m2": _field(m2),
                "zocalos": [],
                "frentin": [],
                "regrueso": [],
                # PR #405 — cantidad propagada al tramo. El handoff a
                # calculator usa este campo para `pieces[].quantity`.
                "quantity": quantity,
                "_manual": True,
                # `_manual` solo habilita la edición en la UI; no significa que
                # el operador haya tocado el tramo. `_from_text` evita que el
                # despiece lo muestre como EDITADO al abrirlo.
                "_from_text": True,
            }
            if p.get("ambiente"):
                tramo["_ambiente"] = str(p["ambiente"]).strip()
                # La pieza que se llama como un ambiente aparte («Mesada isla») es de ESE ambiente, aunque la IA la
                # haya marcado como cocina: así la isla tiene sus propias preguntas en el Paso 2.
                from app.modules.quote_engine.context_requirements import ambiente_extra_en
                _extra = ambiente_extra_en(descripcion)
                if _extra:
                    tramo["_ambiente"] = _extra
            # Si hay zócalos pendientes sin tramo previo, asignarlos al primer tramo
            if pending_zocalos and not tramos:
                tramo["zocalos"].extend(pending_zocalos)
                pending_zocalos = []
            if pending_faldones and not tramos:
                tramo["frentin"].extend(pending_faldones)
                pending_faldones = []
            tramos.append(tramo)
        elif is_faldon(p) and isinstance(alto, (int, float)) and alto > 0:
            # Faldón/frentín: va a `tramo.frentin` (el calculador cobra FALDON + CORTE45
            # por ml). Antes caía en zócalo y se perdía esa mano de obra.
            f_unit = _round_half_up(float(largo) * float(alto), 2)
            faldon = {
                "lado": (str(p.get("description") or "").lower()
                         .replace("faldón", "").replace("faldon", "")
                         .replace("frentín", "").replace("frentin", "").strip() or "frente"),
                "ml": float(largo),
                "alto_m": float(alto),
                "m2": _round_half_up(f_unit * quantity, 2),
                "quantity": quantity,
                "status": "CONFIRMADO",
            }
            if p.get("alto_por_defecto"):
                faldon["alto_por_defecto"] = True
            if tramos:
                tramos[-1]["frentin"].append(faldon)
            else:
                pending_faldones.append(faldon)
        elif alto is not None and isinstance(alto, (int, float)) and alto > 0:
            # Es un zócalo — asignar al último tramo, o dejarlo pendiente.
            # El zócalo hereda la quantity del tramo padre (24 mesadas →
            # 24 zócalos). Si el LLM ya pasó `quantity` para el zócalo,
            # respetarla; si no, heredar del tramo previo en el final.
            #
            # PR #408 — `m2` del zócalo ya multiplicado por quantity.
            # `parsed_pieces_to_card` ya escribe `m2 = ml × alto × quantity`
            # como m² total del zócalo (consistente con tramo.m2 que ya
            # viene multiplicado por #405). Cualquier consumer (frontend
            # render, build_verified_context, etc.) puede leer `m2`
            # directamente sin recalcular ni re-multiplicar.
            #
            # `lado` lleva sufijo `(×N)` cuando quantity > 1 — espejo del
            # tratamiento del tramo. Sin esto el operador veía
            # "M1 mesada (×24)" pero el zócalo abajo decía solo "atrás"
            # (mismo bug que motivó este PR).
            import re as _re_lado
            _desc_lado = str(p.get("description") or "trasero")
            if "alzada" in _desc_lado.lower():
                # «Cocina alzada corrida» → lado «Cocina corrida»; el rótulo ya dice «Alzada».
                base_lado = _re_lado.sub(r"(?i)\balzada\b", "", _desc_lado).replace("Zócalo", "").strip() or "corrida"
            else:
                base_lado = _desc_lado.replace("Zócalo ", "").replace("Zócalo", "").strip() or "trasero"
            lado_display = f"{base_lado} (×{quantity})" if quantity > 1 else base_lado
            ml_v = float(largo)
            alto_v = float(alto)
            # PR #408 — m² total del zócalo (ya multiplicado por quantity).
            # PR #409 — round_half_up sobre m²/u, después multiplicar
            # por quantity. Antes hacíamos `round(ml × alto × qty, 2)`
            # (multiply-then-round) que daba 4.61 para M1 (1.92×0.10×24)
            # cuando el operador esperaba 4.56. La regla unificada es:
            #   m²/u  = round_half_up(ml × alto, 2)
            #   m²    = round_half_up(m²/u × quantity, 2)
            m2_unit_zocalo = _round_half_up(ml_v * alto_v, 2)
            es_alzada = "alzada" in str(p.get("description") or "").lower()
            zocalo = {
                "tipo": "alzada" if es_alzada else "zocalo",
                "lado": lado_display,
                "ml": ml_v,
                "alto_m": alto_v,
                "m2": _round_half_up(m2_unit_zocalo * quantity, 2),
                "status": "CONFIRMADO",
                "opus_ml": None,
                "sonnet_ml": None,
                # PR #405 — quantity del zócalo. Si el LLM no lo extrajo,
                # se hereda del tramo padre más abajo (resolución en 2 pasos).
                "quantity": quantity,
            }
            if p.get("alto_por_defecto"):
                zocalo["alto_por_defecto"] = True
            if tramos:
                tramos[-1]["zocalos"].append(zocalo)
            else:
                pending_zocalos.append(zocalo)

    if not tramos:
        return None

    # Cualquier zócalo todavía pendiente (no había tramos aún) se cuelga del primero
    if pending_zocalos:
        tramos[0]["zocalos"].extend(pending_zocalos)
    if pending_faldones:
        tramos[0]["frentin"].extend(pending_faldones)

    # PR #405 — herencia de quantity para zócalos del último tramo.
    # Si el LLM no extrajo quantity para un zócalo (ej: solo dice
    # "zócalo 5cm" después de la mesada con ×24), el zócalo arranca con
    # quantity=1 (el default del parser). Lo sobrescribimos con la
    # quantity del tramo padre — caso DYSCON: 24 mesadas → 24 zócalos.
    # Si el zócalo trae quantity > 1 explícita del LLM, respetarla.
    #
    # PR #408 — al heredar quantity, también recomputar `m2` y agregar
    # sufijo `(×N)` al `lado` (porque ambos se calcularon arriba con
    # quantity=1 default).
    for t in tramos:
        t_qty = t.get("quantity", 1)
        if t_qty <= 1:
            continue
        for f in t["frentin"]:
            if f.get("quantity", 1) <= 1:
                f["quantity"] = t_qty
                f["m2"] = _round_half_up(_round_half_up(f["ml"] * f["alto_m"], 2) * t_qty, 2)
        for z in t["zocalos"]:
            if z.get("quantity", 1) <= 1:
                z["quantity"] = t_qty
                # PR #409 — round-unit-then-multiply (mismo patrón que
                # la creación). Antes: `round(ml × alto × qty, 2)` daba
                # 4.61 para zócalos hereditarios M1×24; ahora 4.56.
                _m2_unit = _round_half_up(
                    z.get("ml", 0) * z.get("alto_m", 0), 2
                )
                z["m2"] = _round_half_up(_m2_unit * t_qty, 2)
                # Sufijo (×N) al display del lado (idempotente: solo
                # agrega si no estaba ya).
                _lado = z.get("lado") or "trasero"
                if f"(×{t_qty})" not in _lado:
                    z["lado"] = f"{_lado} (×{t_qty})"

    # PR #405 + #408 — total m² del sector, todo ya multiplicado.
    #   - tramo.m2.valor ya viene con quantity aplicado (#405).
    #   - zocalo.m2 ya viene con quantity aplicado (#408).
    # Equivalente al cálculo viejo `ml * alto_m * quantity`, pero leyendo
    # el campo persistido — fuente única de verdad para que el frontend
    # pueda mostrar el mismo número sin recalcular.
    m2_total_valor = round(
        sum(t["m2"]["valor"] for t in tramos)
        + sum(z.get("m2", 0) for t in tramos for z in t["zocalos"]),
        2,
    )

    sectores = _sectores_por_ambiente(tramos, m2_total_valor)

    return {
        "sectores": sectores,
        "requires_human_review": bool(otros_materiales),
        "otros_materiales": otros_materiales,
        "material_principal": (
            next((str(p["material"]).strip() for p in pieces if p.get("material")), None) or material
        ) if otros_materiales else None,
        "conflict_fields": [],
        "source": "TEXT",
        "view_type": "texto",
        "view_type_reason": "Card generada desde texto del operador (sin plano adjunto)",
        "m2_warning": (
            "No se leyó la medida de: " + ", ".join(parsed["sin_medida"]) + ". Agregala en el despiece."
            if parsed.get("sin_medida") else None
        ),
        "sin_medida": list(parsed.get("sin_medida") or []),
        "_retry": True,
    }


async def parse_brief_to_card(notes: str, material: str, project: str = "") -> dict | None:
    """Parsea un brief de texto y devuelve la card editable lista para
    emitir como chunk `dual_read_result`, o `None` si no hay medidas.
    """
    # Un texto sin ninguna medida ni se le manda al modelo: «vanitory en dos opciones de mármol» volvía como un
    # vanitory de 0,60 × 0,50 inventado, que el Paso 2 mostraba como si el brief lo hubiera dicho.
    if not texto_trae_medidas(notes):
        return None
    parsed = await parse_measurements(notes, material, project)
    if not parsed:
        return None
    # El modelo a veces inventa una medida aunque el texto traiga otras («vanitory con zócalo de 10 cm»): solo pasa
    # lo que el texto respalda; lo demás queda como «falta la medida».
    parsed = respaldar_piezas(parsed, notes)
    if not parsed["pieces"]:
        # H6: el texto trae medidas pero el respaldo descartó TODAS las piezas del modelo. Devolver None dejaba seguir «sin
        # tarjeta» (el agente clásico calculaba con la lectura del modelo, sin anclar a nada). Ahora queda una tarjeta sin
        # tramos con esas piezas en «falta la medida»: el Paso 2 las pide y el validador frena la emisión.
        # Solo si el texto trae una medida de PIEZA (un par «A x B» o un largo suelto): un texto con apenas «zócalo de 10 cm»
        # o un recorte de bacha no tiene medida de mesada y sigue como antes (None).
        return _card_sin_respaldo(parsed.get("_sin_respaldo") or []) if _texto_trae_medida_de_pieza(notes) else None
    card = parsed_pieces_to_card(parsed, material)
    if card:
        _pedir_medida_de(card, parsed.get("_sin_respaldo") or [])
    return card


def _texto_trae_medida_de_pieza(notes: str) -> bool:
    """¿El texto trae una medida de pieza: un par «A x B», o un largo suelto de al menos `contexto.parser_largo_min_pieza_m`
    (0,5 m por defecto; un alto de zócalo o el lado de un recorte son menores)?"""
    from app.modules.quote_engine.brief_measures import brief_medidas

    pares, sueltas = brief_medidas(notes, _excluye_contexto(), _recorte_max_m())
    minimo = _cfg("contexto.parser_largo_min_pieza_m", 0.5)
    minimo = float(minimo) if isinstance(minimo, (int, float)) and not isinstance(minimo, bool) and minimo > 0 else 0.5
    return bool(pares) or any(x >= minimo for x in sueltas)


def _card_sin_respaldo(nombres: list[str]) -> dict | None:
    """Tarjeta sin medidas para piezas que el modelo leyó y el texto no respalda (`None` si no hubo ninguna)."""
    if not nombres:
        return None
    card = {
        "source": "TEXT", "view_type": "texto", "sectores": [], "sin_medida": [], "ambiguedades": [],
        "m2_warning": "No se pudo respaldar la medida con lo que escribiste: " + ", ".join(nombres) + ". Cargala en el Paso 2.",
        "requires_human_review": False, "otros_materiales": [], "material_principal": None, "conflict_fields": [], "_retry": True,
    }
    _pedir_medida_de(card, nombres)
    card["sin_medida"] = list(dict.fromkeys(nombres))
    return card if card["sectores"] else None


def _pedir_medida_de(card: dict, nombres: list[str]) -> None:
    """Las piezas descartadas por falta de respaldo quedan en `piezas_sin_medida` del sector de su ambiente (como una
    tarjeta sin medidas), para que el Paso 2 las pida. Si el nombre no dice ambiente, queda solo el aviso general."""
    from app.modules.quote_engine.context_requirements import ambientes_config, normalizar_ambiente

    for nombre in nombres:
        clave = normalizar_ambiente(nombre)
        sector = next((x for x in card["sectores"] if x.get("tipo") == clave), None)
        if clave == "_otro":
            # «Mesada» / «Mesada tramo 1»: el nombre no dice ambiente → va al primer sector (el único, si hay uno solo).
            # Nunca se pierde: una mesada con medida en el texto sin tramo tiene que bloquear.
            sector = card["sectores"][0] if card["sectores"] else None
            if sector is None:
                continue
        if sector is None:
            sector = {"id": f"sector_{len(card['sectores']) + 1}", "tipo": clave,
                      "etiqueta": (ambientes_config().get(clave) or {}).get("etiqueta") or clave.title(),
                      "tramos": [], "ambiguedades": [], "_manual": True}
            card["sectores"].append(sector)
        sector.setdefault("piezas_sin_medida", []).append(nombre)
