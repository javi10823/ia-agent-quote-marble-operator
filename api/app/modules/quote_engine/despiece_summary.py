"""Resumen del despiece: qué detectó el agente, qué falta y qué preguntas quedan.

Función pura (no toca la base ni llama a modelos): lee el `dual_read_result` ya guardado y arma
un resumen para el panel del despiece. Las severidades y las opciones recomendadas de cada
pregunta viven en la config editable (`despiece_summary.*` en /configuracion), no acá.
"""
from __future__ import annotations

import re

from app.core import company_config
from app.modules.quote_engine.piece_review import tramo_review_reason, zocalo_review_reason

BLOQUEANTE = "bloqueante"
REVISAR = "revisar"

# Respaldo si la clave todavía no llegó a la config de la base (mismos valores que catalog/config.json).
_SEVERIDAD_RESPALDO = {
    "medida_faltante": BLOQUEANTE,
    "descartado": BLOQUEANTE,
    "alto_por_defecto": REVISAR,
    "verificar": REVISAR,
    "ambiguedad": REVISAR,
}


# Política de preguntas (respaldo; la real vive en config `despiece_summary.preguntas`).
# modo: "preguntar" = se muestra · "asumir" = no se pregunta, se usa la regla del taller y se lista
# en «Asumí» · "contexto" = es del Paso 2 (datos del presupuesto): NUNCA se pregunta acá. Si falta, el
# Paso 2 no deja seguir; en el despiece solo se pregunta lo que sale del plano.
_PREGUNTAS_RESPALDO = {
    "isla_profundidad": {"modo": "preguntar"},
    "isla_patas": {"modo": "preguntar", "solo_si_estan_escritas": True},
    "material": {"modo": "contexto"},
    "localidad": {"modo": "contexto"},
    "anafe_count": {"modo": "contexto"},
    "isla_presence": {"modo": "preguntar"},
    "zocalos": {"modo": "asumir", "asumo": "zócalo solo donde el plano lo marca"},
    "alzada": {"modo": "asumir", "asumo": "sin alzada"},
    "frentin": {"modo": "asumir", "asumo": "sin frentín"},
    "regrueso": {"modo": "asumir", "asumo": "sin regrueso"},
    "colocacion": {"modo": "contexto"},
    "isla_patas_alto": {"modo": "asumir", "asumo": "patas de 90 cm"},
    "pileta_simple_doble": {"modo": "contexto"},
}
_MAX_RESPALDO = 3
_REGION_RE = re.compile(r"Regi[oó]n\s+(\w+)", re.IGNORECASE)
# Avisos del lector de piezas (`scanned_plan_pieces`) que repiten una fila del despiece.
_NOTA_LEIDO_RE = re.compile(
    r"(?P<desc>.+): (?P<tipo>zocalo|alzada) (?P<ml>\d+\.\d\d) × (?P<alto>\d+\.\d\d) m leído del plano")
_NOTA_SUMA_RE = re.compile(r"(?P<desc>.+): medida armada sumando cotas del plano")


def _politica(qid: str) -> dict:
    cfg = company_config.get("despiece_summary.preguntas", None)
    if isinstance(cfg, dict) and isinstance(cfg.get(qid), dict):
        return cfg[qid]
    return _PREGUNTAS_RESPALDO.get(qid, {"modo": "preguntar"})


def _tope(clave: str) -> int:
    v = company_config.get(f"despiece_summary.{clave}", None)
    return int(v) if isinstance(v, (int, float)) and v >= 1 else _MAX_RESPALDO


def _severidad(kind: str) -> str:
    cfg = company_config.get("despiece_summary.severidad", None)
    if isinstance(cfg, dict) and cfg.get(kind) in (BLOQUEANTE, REVISAR):
        return cfg[kind]
    return _SEVERIDAD_RESPALDO.get(kind, REVISAR)


def _num(v) -> float | None:
    if isinstance(v, dict):
        v = v.get("valor")
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _m2_pieza(largo: float, alto: float, cantidad: int = 1) -> float:
    """m² de una pieza como los suma la tabla del despiece: el unitario a 2 decimales (half-up) × la cantidad."""
    from app.modules.quote_engine.calculator import _round_half_up

    return _round_half_up(_round_half_up(largo * alto, 2) * max(1, cantidad), 2)


def _cantidad(v) -> int:
    try:
        return max(1, int(v or 1))
    except (TypeError, ValueError):
        return 1


def _gap(kind: str, piece_id: str | None, reason: str) -> dict:
    return {"kind": kind, "piece_id": piece_id, "reason": reason, "severity": _severidad(kind)}


def _preguntas(dual_read: dict, context: dict | None = None) -> tuple[list[dict], list[str], int]:
    """(preguntas a mostrar, supuestos «Asumí», cuántas quedaron fuera por el tope)."""
    from app.modules.quote_engine.pending_questions import patas_nombradas

    recomendadas = company_config.get("despiece_summary.preguntas_recomendadas", None)
    recomendadas = recomendadas if isinstance(recomendadas, dict) else {}
    respondidas = {a.get("id") for a in dual_read.get("operator_answers") or [] if isinstance(a, dict)}
    out: list[dict] = []
    asumidos: list[str] = []
    altos_patas = _altos_de_patas(dual_read)
    dibujadas = _patas_dibujadas(dual_read)
    for q in dual_read.get("pending_questions") or []:
        if not isinstance(q, dict) or not q.get("id"):
            continue
        qid = q["id"]
        pol = _politica(qid)
        modo = pol.get("modo", "preguntar")
        if qid in respondidas or modo == "contexto":
            continue  # las de contexto son del Paso 2, no del despiece
        if qid == "isla_patas" and pol.get("solo_si_estan_escritas", True):
            # Las patas que nadie escribió ni nombró no se preguntan. Lecturas viejas: se mira en sus notas.
            nombrada = q.get("nombrada")
            if nombrada is None:
                nombrada = patas_nombradas("", dual_read)
            if not nombrada or altos_patas:
                continue
        if modo == "asumir":
            texto = pol.get("asumo")
            if qid == "isla_patas_alto":  # solo se dice un alto si hay patas armadas, y el de esas piezas
                texto = f"patas de {round(altos_patas[0] * 100)} cm" if altos_patas else None
            if texto and texto not in asumidos:
                asumidos.append(str(texto))
            continue
        # «Otra combinación» de patas no arma piezas: no se ofrece.
        opciones = [o for o in q.get("options") or [] if isinstance(o, dict)
                    and not (qid == "isla_patas" and o.get("value") == "custom")]
        valores = {str(o.get("value")) for o in opciones}
        rec = recomendadas.get(qid)
        out.append({
            "id": qid,
            "label": q.get("label") or "",
            "question": q.get("question") or "",
            "options": opciones,
            "detail_placeholder": q.get("detail_placeholder") or None,
            "recommended": str(rec) if rec is not None and str(rec) in valores else None,
        })
    isla = any(str(s.get("tipo") or "").lower() == "isla" for s in dual_read.get("sectores") or [])
    if isla and not (altos_patas or dibujadas or any(q["id"] == "isla_patas" for q in out)):
        asumidos.append("isla sin patas")
    tope = _tope("max_preguntas")
    return out[:tope], asumidos, max(0, len(out) - tope)


def _altos_de_patas(dual_read: dict) -> list[float]:
    """Altos de las patas de isla que están en el despiece como piezas armadas (las que se cobran)."""
    return [a for s in dual_read.get("sectores") or [] for t in s.get("tramos") or []
            if t.get("_derived_kind") == "isla_pata" and (a := _num(t.get("ancho_m")))]


def _lado_de_pata(texto: str, largo: float | None, isla: tuple[float | None, float | None]) -> str | None:
    """"frontal", "lateral" o None (no se sabe): lo dice el texto o, si no, la medida contra la de la isla."""
    if re.search(r"front|frente", texto):
        return "frontal"
    if re.search(r"lateral|\bizq|\bder", texto):
        return "lateral"
    del_largo, del_ancho = (v is not None and largo is not None and abs(largo - v) <= 0.02 for v in isla)
    return None if del_largo == del_ancho else ("frontal" if del_largo else "lateral")


def _patas_dibujadas(dual_read: dict) -> list[str | None]:
    """El lado de cada pata que ya es pieza sin pasar por la pregunta: leída como lateral de la isla (faldón alto),
    leída como pieza «pata» o cargada a mano. Una mesada que solo la nombra («Isla con patas») no es una pata."""
    lados: list[str | None] = []
    for s in dual_read.get("sectores") or []:
        es_isla = str(s.get("tipo") or "").lower() == "isla"
        mesada = next((t for t in s.get("tramos") or [] if not t.get("_derived")), {})
        medidas = (_num(mesada.get("largo_m")), _num(mesada.get("ancho_m")))
        for t in s.get("tramos") or []:
            if t.get("_derived") or not (es_isla or t.get("_manual")):
                continue
            texto = str(t.get("descripcion") or "").lower()
            sin_mencion = re.sub(r"(?:\b(?:con|sin|incluye)|\+)\s+(?:las\s+|sus\s+)?patas?\b.*", "", texto)
            if re.search(r"\bpatas?\b(?!\s+(?:de\s+(?:la\s+)?)?[lu]\b)", sin_mencion):
                veces = _cantidad(t.get("quantity")) * (2 if "laterales" in texto else 1)
                lados += [_lado_de_pata(texto, _num(t.get("largo_m")), medidas)] * veces
                continue
            for f in t.get("frentin") or [] if es_isla else []:
                if (_num(f.get("alto_m")) or 0) >= 0.5:
                    lado = _lado_de_pata(str(f.get("lado") or "").lower(), _num(f.get("ml")), medidas)
                    lados += [lado] * _cantidad(f.get("quantity"))
    return lados


def _sin_las_dibujadas(piezas: list[dict], dual_read: dict) -> list[dict]:
    """De las patas pedidas, las que todavía no están en el despiece: ninguna se cobra dos veces."""
    quedan = _patas_dibujadas(dual_read)
    out = []
    for p in piezas:
        lado = "frontal" if "frontal" in p["description"].lower() else "lateral"
        if lado in quedan:
            quedan.remove(lado)
        else:
            out.append(p)
    return out


def _repite_una_fila(texto: str, sectores: list) -> bool:
    """El aviso suelto del lector sobre una pieza que ya es una fila (con su propia marca si hace falta): no suma otra
    duda. El de un faldón, o el de un zócalo con alto por defecto, es la única marca que tiene: se deja."""
    tramos = [t for s in sectores for t in s.get("tramos") or []]
    if m := _NOTA_SUMA_RE.fullmatch(texto):
        return any(str(t.get("descripcion")) == m["desc"] for t in tramos)
    if not (m := _NOTA_LEIDO_RE.fullmatch(texto)):
        return False
    return any(
        str(t.get("descripcion")) == m["desc"] and z.get("tipo") == m["tipo"] and not z.get("alto_por_defecto")
        and (ml := _num(z.get("ml"))) is not None and f"{ml:.2f}" == m["ml"]
        and (alto := _num(z.get("alto_m"))) is not None and f"{alto:.2f}" == m["alto"]
        for t in tramos for z in t.get("zocalos") or [])


def _agrupar_dudas(gaps: list[dict]) -> list[dict]:
    """Junta las dudas por tipo: 1 línea «N medidas por confirmar» en vez de N filas repetidas.
    El texto técnico queda en `detail`, que el panel muestra colapsado."""
    faltan = [g for g in gaps if g["severity"] == BLOQUEANTE]
    dudan = [g for g in gaps if g["severity"] != BLOQUEANTE]
    out: list[dict] = []
    if faltan:
        ids = [g["piece_id"] for g in faltan if g["piece_id"]]
        n = len(faltan)
        out.append({"kind": "faltan", "severity": BLOQUEANTE, "piece_ids": ids,
                    "reason": f"{n} pieza{'s' if n != 1 else ''} con datos que faltan", "detail": [g["reason"] for g in faltan]})
    if dudan:
        ids = list(dict.fromkeys(g["piece_id"] for g in dudan if g["piece_id"]))
        sueltas = [g for g in dudan if not g["piece_id"]]
        n = len(ids) + len(sueltas)
        out.append({"kind": "medidas", "severity": REVISAR, "piece_ids": ids,
                    "reason": f"{n} medida{'s' if n != 1 else ''} por confirmar", "detail": [g["reason"] for g in dudan]})
    return out


def build_despiece_summary(dual_read: dict | None, context: dict | None = None) -> dict:
    """{detected, gaps, questions, assumed, notes, status}. Con `dual_read` vacío devuelve todo en cero.

    `context` = lo que el Paso 2 ya cargó ({material, localidad, anafe}): esas preguntas no se repiten.
    Las dudas llegan agrupadas y las preguntas con tope; el resto se asume con la regla del taller.
    """
    dr = dual_read if isinstance(dual_read, dict) else {}
    sectores = dr.get("sectores") or []
    gaps: list[dict] = []
    tramos_n = 0
    m2 = m2_mesadas = zocalo_ml = alzada_ml = faldon_ml = 0.0
    faldones_n = 0
    ambiguedades: list[str] = []
    altos_defecto = False
    anafe_resuelto = isinstance(context, dict) and context.get("anafe") is not None

    for sector in sectores:
        for amb in sector.get("ambiguedades") or []:
            texto = amb.get("texto") if isinstance(amb, dict) else amb
            if texto:
                ambiguedades.append(str(texto))
        for n, tramo in enumerate(sector.get("tramos") or [], 1):
            tid = str(tramo.get("id") or f"t{n}")
            tramos_n += 1
            largo, ancho = _num(tramo.get("largo_m")), _num(tramo.get("ancho_m"))
            qty = max(1, int(tramo.get("quantity") or 1)) if str(tramo.get("quantity") or 1).isdigit() else 1
            if largo is None or ancho is None:
                gaps.append(_gap("medida_faltante", tid, "Falta una medida de la mesada: completala contra el plano"))
            else:
                m2_mesadas += _m2_pieza(largo, ancho, qty)
                razon = tramo_review_reason(tramo)
                if razon:
                    gaps.append(_gap("verificar", tid, razon))
            for idx, z in enumerate(tramo.get("zocalos") or [], 1):
                zid = f"{tid}-z{idx}"
                ml, alto = _num(z.get("ml")), _num(z.get("alto_m"))
                if ml is None or alto is None:
                    gaps.append(_gap("descartado", zid, "Un zócalo o alzada sin largo o alto no se muestra: cargalo a mano"))
                    continue
                m2 += _m2_pieza(ml, alto, _cantidad(z.get("quantity")))
                if z.get("tipo") == "alzada":
                    alzada_ml += ml
                else:
                    zocalo_ml += ml
                if z.get("alto_por_defecto"):
                    altos_defecto = True
                else:
                    razon = zocalo_review_reason(z)
                    if razon:
                        gaps.append(_gap("verificar", zid, razon))
            for idx, f in enumerate(tramo.get("frentin") or [], 1):
                fid = f"{tid}-f{idx}"
                ml, alto = _num(f.get("ml")), _num(f.get("alto_m"))
                if ml is None or alto is None:
                    gaps.append(_gap("descartado", fid, "Un faldón sin largo o alto no se muestra: cargalo a mano"))
                    continue
                faldones_n += 1
                faldon_ml += ml
                m2 += _m2_pieza(ml, alto, _cantidad(f.get("quantity")))
                if f.get("alto_por_defecto"):
                    altos_defecto = True

            for r in tramo.get("regrueso") or []:  # el regrueso también es una fila de la tabla
                ml, alto = _num(r.get("ml")), _num(r.get("alto_m"))
                if ml is not None and alto is not None:
                    m2 += _m2_pieza(ml, alto, _cantidad(r.get("quantity")))

    # Una ambigüedad de «Región R4» que ya tiene su tramo marcado es la misma duda: no se repite.
    con_aviso = {g["piece_id"] for g in gaps}
    for texto in ambiguedades:
        m = _REGION_RE.search(texto)
        if m and m.group(1) in con_aviso:
            continue
        if anafe_resuelto and "anafe" in texto.lower():
            continue
        if _repite_una_fila(texto, sectores):
            continue
        gaps.append(_gap("ambiguedad", m.group(1) if m else None, texto))

    gaps = _agrupar_dudas(gaps)[: _tope("max_dudas")]
    questions, asumidos, fuera = _preguntas(dr, context)
    if altos_defecto:
        asumidos.append("alto de zócalo o faldón que no figura en el plano: el de la configuración")
    bloqueantes = sum(1 for g in gaps if g["severity"] == BLOQUEANTE)
    pendientes = len(gaps) + len(questions)
    nivel = "bloqueado" if bloqueantes else ("revisar" if pendientes else "listo")
    if nivel == "listo":
        siguiente = "Revisá las piezas y confirmá"
    elif nivel == "bloqueado":
        siguiente = "Completá los datos que faltan antes de confirmar"
    else:
        siguiente = f"{pendientes} cosa{'s' if pendientes != 1 else ''} antes de confirmar"
    return {
        "detected": {
            "sectores": len(sectores),
            "mesadas": tramos_n,
            # `m2` = lo mismo que suma la tabla del despiece (mesadas + zócalos + alzadas + faldones + regrueso);
            # `m2_mesadas` = solo las mesadas.
            "m2": round(m2 + m2_mesadas, 2),
            "m2_mesadas": round(m2_mesadas, 2),
            "zocalo_ml": round(zocalo_ml, 2),
            "alzada_ml": round(alzada_ml, 2),
            "faldones": faldones_n,
            "faldon_ml": round(faldon_ml, 2),
        },
        "gaps": gaps,
        "questions": questions,
        "questions_hidden": fuera,
        "assumed": asumidos,
        "notes": [n for n in dr.get("operator_notes") or [] if isinstance(n, str)],
        "status": {"level": nivel, "bloqueantes": bloqueantes, "a_revisar": len(gaps) - bloqueantes,
                   "preguntas": len(questions), "pendientes": pendientes, "next_action": siguiente},
    }


def apply_pending_answers(dual_read: dict, answers: list[dict], note: str | None = None) -> str | None:
    """Aplica por código las respuestas a las preguntas pendientes del despiece (sin modelo).

    Devuelve None si salió bien o un código de error: `pregunta_no_encontrada` si el id no está
    pendiente, `respuesta_invalida` si el valor no es una de las opciones. Las preguntas respondidas
    se quitan de `pending_questions` y se anotan en `operator_answers`.
    """
    from app.modules.quote_engine.pending_questions import apply_answers

    pendientes = {q.get("id"): q for q in dual_read.get("pending_questions") or [] if isinstance(q, dict)}
    for a in answers:
        q = pendientes.get(a.get("id"))
        if q is None:
            return "pregunta_no_encontrada"
        valores = {str(o.get("value")) for o in q.get("options") or [] if isinstance(o, dict)}
        if valores and str(a.get("value")) not in valores:
            return "respuesta_invalida"
    if note and note.strip():
        dual_read.setdefault("operator_notes", []).append(note.strip()[:500])
    if answers:
        apply_answers(dual_read, answers)
        piezas = _materializar_patas(dual_read, answers)
        if any(a.get("id") == "isla_patas" and a.get("value") != "no" for a in answers) and not piezas:
            return "patas_sin_piezas"
    ids = {a["id"] for a in answers}
    dual_read["pending_questions"] = [q for q in dual_read.get("pending_questions") or [] if q.get("id") not in ids]
    dual_read.setdefault("operator_answers", []).extend(answers)
    return None


def _materializar_patas(dual_read: dict, nuevas: list[dict]) -> list[dict]:
    """Las patas de la isla son piezas del despiece: se arman igual que al confirmar el contexto.
    Si no se preguntó el alto (se asume), se usa el de la configuración (`measurements.default_pata_height`).

    Devuelve las piezas pedidas; se agregan las que no estén ya dibujadas. Sin respuesta de patas, o si no se pueden
    armar, el despiece queda como estaba."""
    from app.modules.quote_engine.dual_reader import build_derived_isla_pieces, merge_derived_pieces_into_dual_read

    todas = [a for a in (dual_read.get("operator_answers") or []) if isinstance(a, dict)] + list(nuevas)
    patas = next((a for a in reversed(todas) if a.get("id") == "isla_patas"), None)
    if patas is None:
        return []
    if not any(a.get("id") == "isla_patas_alto" for a in todas):
        alto = company_config.get("measurements.default_pata_height", 0.90)
        todas.append({"id": "isla_patas_alto", "value": f"{float(alto):.2f}"})
    piezas, _avisos = build_derived_isla_pieces(operator_answers=todas, verified_measurements=dual_read)
    if not any(str(s.get("tipo") or "").lower() == "isla" for s in dual_read.get("sectores") or []):
        return []
    if piezas or patas.get("value") == "no":
        fusionado = merge_derived_pieces_into_dual_read(dual_read, _sin_las_dibujadas(piezas, dual_read))
        dual_read.clear()
        dual_read.update(fusionado)
    return piezas


def cargar_patas_escritas(dual_read: dict, textos: list[str] | str) -> None:
    """Las patas escritas en el plano o por el operador se cargan solas; lo que no se entiende se pregunta.
    Modifica en el lugar."""
    from app.modules.quote_engine.pending_questions import apply_isla_patas_answer, patas_escritas, patas_nombradas

    pendientes = dual_read.get("pending_questions") or []
    for q in pendientes:
        if q.get("id") == "isla_patas":
            q["nombrada"] = patas_nombradas(textos, dual_read)
    if any(a.get("id") == "isla_patas" for a in dual_read.get("operator_answers") or []) or None in _patas_dibujadas(dual_read):
        return  # ya contestadas, o hay una pata dibujada que no se sabe de qué lado es: se pregunta
    escritas = patas_escritas(textos, dual_read)
    if not escritas:
        return
    valor, alto = escritas
    respuestas = [{"id": "isla_patas", "value": valor, "source": "plano"}]
    if alto:
        respuestas.append({"id": "isla_patas_alto", "value": f"{alto:.2f}", "source": "plano"})
    if not _materializar_patas(dual_read, respuestas):
        return
    apply_isla_patas_answer(dual_read, respuestas[0])
    dual_read.setdefault("operator_answers", []).extend(respuestas)
    ids = {a["id"] for a in respuestas}
    if pendientes:
        dual_read["pending_questions"] = [q for q in dual_read.get("pending_questions") or [] if q.get("id") not in ids]
