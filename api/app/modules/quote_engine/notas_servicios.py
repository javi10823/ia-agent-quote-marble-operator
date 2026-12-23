"""Servicios que el plano pide por escrito y el modelo no siempre arma: buña, agujero de pileta
de apoyo en baños y terminación recta del faldón. Todo determinístico, sobre las notas del
plano (capa de texto del PDF) y el despiece leído.

Terminaciones del faldón (decisión de Javi, 04/12): a 45°, recto, o recto con buña. El corte 45
se cobra solo cuando la terminación es a 45°; si el plano pide buña o dice recto, no.
"""
from __future__ import annotations

import re
import unicodedata

_CID = re.compile(r"\(cid:(\d+)\)")


def decodificar_cid(texto: str) -> str:
    """Fuentes sin tabla de caracteres: pdfplumber devuelve '(cid:NN)'. En las fuentes Arial de
    AutoCAD, el glifo NN es el carácter ASCII NN+29, y la Ñ cae en 102. Si no se puede decodificar
    con seguridad, deja el texto tal cual."""
    def un(m: re.Match) -> str:
        n = int(m.group(1))
        if n == 102:
            return "Ñ"
        c = n + 29
        return chr(c) if 32 <= c < 127 else m.group(0)
    return _CID.sub(un, texto or "")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if unicodedata.category(c) != "Mn"))


def _es_bano(desc: str) -> bool:
    d = _norm(desc)
    return any(k in d for k in ("bano", "toilet", "vanitory"))


def servicios_desde_notas(notas: list[str] | None, dual: dict | None) -> dict:
    """{'pileta_apoyo_extra': N, 'buna': bool, 'faldon_recto': bool} (solo las claves que aplican)."""
    todas = [_norm(decodificar_cid(n)) for n in (notas or [])]
    out: dict = {}
    buna = any("buna" in n for n in todas)
    recto = any(("frentinrecto" in n or "faldonrecto" in n) for n in todas)
    if buna:
        out["buna"] = True
    if buna or recto:
        out["faldon_recto"] = True
    # Pileta de apoyo en baño: la nota habla de bacha/pileta de apoyo y de baño. Se cobra un
    # agujero por cada mesada de baño o toilette del despiece (1 si no hay despiece que contar).
    if any(("apoyo" in n and ("bacha" in n or "pileta" in n or "embudo" in n) and "bano" in n) for n in todas):
        tramos = [t for s in (dual or {}).get("sectores") or [] for t in s.get("tramos") or []]
        n_banos = sum(1 for t in tramos if _es_bano(t.get("descripcion", "")) and "frentin" not in _norm(t.get("descripcion", "")))
        out["pileta_apoyo_extra"] = n_banos or 1
    return out


def ajustar_apoyo_con_respuestas(ns: dict, inputs: dict, spa: dict | None) -> None:
    """La nota «pileta de apoyo en baño» cuenta UN agujero por mesada de baño; lo contestado ya cuenta los suyos.

    Sin respuesta de pileta no cambia nada. Si el baño contestó otra cosa, la nota no cobra. Si contestó «De apoyo»,
    se completa hasta el número de la nota (ni se suma dos veces ni se pierden baños). Modifica `ns` e `inputs`."""
    from app.modules.quote_engine.context_requirements import normalizar_ambiente, servicios_para_calculo

    n = ns.get("pileta_apoyo_extra")
    contestado = {k: v for k, v in (spa or {}).items() if isinstance(v, dict) and v.get("pileta")}
    if not n or not contestado:
        return
    ns.pop("pileta_apoyo_extra")
    banos = {k: v for k, v in contestado.items() if normalizar_ambiente(k) == "bano"}
    ya = servicios_para_calculo(banos)
    apoyo_ya = ya.get("pileta_apoyo_extra", 0) or (ya.get("pileta_qty", 0) if ya.get("pileta") == "apoyo" else 0)
    if banos and not apoyo_ya:
        return
    falta = max(n - apoyo_ya, 0)
    if inputs.get("pileta") == "apoyo":
        inputs["pileta_qty"] = int(inputs.get("pileta_qty") or 0) + falta
    elif falta:
        ns["pileta_apoyo_extra"] = int(inputs.get("pileta_apoyo_extra") or 0) + falta
