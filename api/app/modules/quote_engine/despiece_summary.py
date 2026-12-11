"""Resumen del despiece: qué detectó el agente, qué falta y qué preguntas quedan.

Función pura (no toca la base ni llama a modelos): lee el `dual_read_result` ya guardado y arma
un resumen para el panel del despiece. Las severidades y las opciones recomendadas de cada
pregunta viven en la config editable (`despiece_summary.*` en /configuracion), no acá.
"""
from __future__ import annotations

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


def _gap(kind: str, piece_id: str | None, reason: str) -> dict:
    return {"kind": kind, "piece_id": piece_id, "reason": reason, "severity": _severidad(kind)}


def _preguntas(dual_read: dict) -> list[dict]:
    recomendadas = company_config.get("despiece_summary.preguntas_recomendadas", None)
    recomendadas = recomendadas if isinstance(recomendadas, dict) else {}
    out = []
    for q in dual_read.get("pending_questions") or []:
        if not isinstance(q, dict) or not q.get("id"):
            continue
        valores = {str(o.get("value")) for o in q.get("options") or [] if isinstance(o, dict)}
        rec = recomendadas.get(q["id"])
        out.append({
            "id": q["id"],
            "label": q.get("label") or "",
            "question": q.get("question") or "",
            "options": [o for o in q.get("options") or [] if isinstance(o, dict)],
            "recommended": str(rec) if rec is not None and str(rec) in valores else None,
        })
    return out


def build_despiece_summary(dual_read: dict | None) -> dict:
    """{detected, gaps, questions, status}. Con `dual_read` vacío devuelve todo en cero."""
    dr = dual_read if isinstance(dual_read, dict) else {}
    sectores = dr.get("sectores") or []
    gaps: list[dict] = []
    tramos_n = 0
    m2 = zocalo_ml = alzada_ml = faldon_ml = 0.0
    faldones_n = 0

    for sector in sectores:
        for amb in sector.get("ambiguedades") or []:
            texto = amb.get("texto") if isinstance(amb, dict) else amb
            if texto:
                gaps.append(_gap("ambiguedad", None, str(texto)))
        for n, tramo in enumerate(sector.get("tramos") or [], 1):
            tid = str(tramo.get("id") or f"t{n}")
            tramos_n += 1
            largo, ancho = _num(tramo.get("largo_m")), _num(tramo.get("ancho_m"))
            qty = max(1, int(tramo.get("quantity") or 1)) if str(tramo.get("quantity") or 1).isdigit() else 1
            if largo is None or ancho is None:
                gaps.append(_gap("medida_faltante", tid, "Falta una medida de la mesada: completala contra el plano"))
            else:
                m2 += largo * ancho * qty
                razon = tramo_review_reason(tramo)
                if razon:
                    gaps.append(_gap("verificar", tid, razon))
            for idx, z in enumerate(tramo.get("zocalos") or [], 1):
                zid = f"{tid}-z{idx}"
                ml, alto = _num(z.get("ml")), _num(z.get("alto_m"))
                if ml is None or alto is None:
                    gaps.append(_gap("descartado", zid, "Un zócalo o alzada sin largo o alto no se muestra: cargalo a mano"))
                    continue
                if z.get("tipo") == "alzada":
                    alzada_ml += ml
                else:
                    zocalo_ml += ml
                if z.get("alto_por_defecto"):
                    gaps.append(_gap("alto_por_defecto", zid, f"Alto no escrito en el plano: se usó {alto:.2f} m por defecto"))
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
                if f.get("alto_por_defecto"):
                    gaps.append(_gap("alto_por_defecto", fid, f"Alto no escrito en el plano: se usó {alto:.2f} m por defecto"))

    bloqueantes = sum(1 for g in gaps if g["severity"] == BLOQUEANTE)
    nivel = "bloqueado" if bloqueantes else ("revisar" if gaps else "listo")
    questions = _preguntas(dr)
    if nivel == "listo":
        siguiente = "Revisá las piezas y confirmá" if not questions else f"Respondé {len(questions)} pregunta(s) y confirmá"
    elif nivel == "bloqueado":
        siguiente = f"Completá {bloqueantes} dato(s) que faltan antes de confirmar"
    else:
        siguiente = f"Revisá {len(gaps)} punto(s) dudoso(s) y confirmá"
    return {
        "detected": {
            "sectores": len(sectores),
            "mesadas": tramos_n,
            "m2": round(m2, 2),
            "zocalo_ml": round(zocalo_ml, 2),
            "alzada_ml": round(alzada_ml, 2),
            "faldones": faldones_n,
            "faldon_ml": round(faldon_ml, 2),
        },
        "gaps": gaps,
        "questions": questions,
        "status": {"level": nivel, "bloqueantes": bloqueantes, "a_revisar": len(gaps) - bloqueantes,
                   "preguntas": len(questions), "next_action": siguiente},
    }
