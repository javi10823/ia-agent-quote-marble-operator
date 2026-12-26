"""Editar el despiece por código, sin pasar por el modelo.

Antes cada cambio de una pieza armaba una frase («Modificá el lavadero: largo 1,7m») que un modelo
interpretaba (≈3 s, y podía entender mal). Acá el operador manda campos y el código los aplica sobre
`dual_read_result`. Los ids son los del despiece: tramo `t1`, zócalo/alzada `t1-z1`, faldón `t1-f1`.
Funciones puras sobre el dict: sin DB ni LLM.
"""
from __future__ import annotations

DEFAULT_ANCHO_M = 0.60
DEFAULT_ALTO_M = 0.05


def _m(mm) -> float:
    return round(float(mm) / 1000.0, 4)


def _find(dr: dict, piece_id: str):
    """(kind, tramo, lista, idx, obj) o None. kind: tramo | zocalo | faldon."""
    for sector in (dr or {}).get("sectores") or []:
        for tramo in sector.get("tramos") or []:
            tid = str(tramo.get("id") or "")
            if tid == piece_id:
                return "tramo", tramo, None, None, tramo
            for i, z in enumerate(tramo.get("zocalos") or []):
                if f"{tid}-z{i + 1}" == piece_id:
                    return "zocalo", tramo, tramo["zocalos"], i, z
            for i, f in enumerate(tramo.get("frentin") or []):
                if f"{tid}-f{i + 1}" == piece_id:
                    return "faldon", tramo, tramo["frentin"], i, f
            for i, r in enumerate(tramo.get("regrueso") or []):
                if f"{tid}-r{i + 1}" == piece_id:
                    return "regrueso", tramo, tramo["regrueso"], i, r
    return None


def _set_field(field: dict | None, value: float) -> dict:
    out = dict(field) if isinstance(field, dict) else {"opus": None, "sonnet": None}
    out["valor"] = value
    out["status"] = "CONFIRMADO"
    return out


def edit_piece(dr: dict, piece_id: str, changes: dict) -> str | None:
    """Aplica `changes` (label, width_mm, depth_mm, quantity, type). Devuelve un error o None."""
    hit = _find(dr, piece_id)
    if hit is None:
        return "pieza_no_encontrada"
    kind, tramo, _lst, _i, obj = hit

    if "width_mm" in changes and not (changes["width_mm"] is not None and float(changes["width_mm"]) > 0):
        return "medida_invalida"
    if "depth_mm" in changes and not (changes["depth_mm"] is not None and float(changes["depth_mm"]) > 0):
        return "medida_invalida"
    if "quantity" in changes and int(changes["quantity"]) < 1:
        return "cantidad_invalida"
    new_type = changes.get("type")
    if new_type is not None:
        allowed = {"tramo": {"encimera"}, "zocalo": {"zocalo", "alzada"}, "faldon": {"faldon"}, "regrueso": {"regrueso"}}[kind]
        if new_type not in allowed:
            return "tipo_no_editable"

    if kind == "tramo":
        if "label" in changes and str(changes["label"]).strip():
            obj["descripcion"] = str(changes["label"]).strip()
        if "width_mm" in changes:
            obj["largo_m"] = _set_field(obj.get("largo_m"), _m(changes["width_mm"]))
        if "depth_mm" in changes:
            obj["ancho_m"] = _set_field(obj.get("ancho_m"), _m(changes["depth_mm"]))
        if "width_mm" in changes or "depth_mm" in changes:
            lm = float((obj.get("largo_m") or {}).get("valor") or 0)
            am = float((obj.get("ancho_m") or {}).get("valor") or 0)
            obj["m2"] = _set_field(obj.get("m2"), round(lm * am, 2))
    else:
        if "label" in changes and str(changes["label"]).strip():
            obj["nombre"] = str(changes["label"]).strip()
        if "width_mm" in changes:
            obj["ml"] = _m(changes["width_mm"])
        if "depth_mm" in changes:
            obj["alto_m"] = _m(changes["depth_mm"])
        if kind == "zocalo" and new_type is not None:
            if new_type == "alzada":
                obj["tipo"] = "alzada"
            else:
                obj.pop("tipo", None)
        obj["status"] = "CONFIRMADO"
    if "quantity" in changes:
        obj["quantity"] = int(changes["quantity"])
    # Lo editó el operador: pasa a EDITADO y deja de figurar «VERIFICAR».
    obj["_manual"] = True
    obj.pop("_from_text", None)
    obj.pop("origen", None)  # ya no es la del Paso 2: reconfirmar el contexto no la pisa
    return None


def add_piece(dr: dict, piece: dict) -> tuple[str | None, str | None]:
    """Agrega una pieza. `piece`: type, label, width_mm, depth_mm, quantity. → (id nuevo, error)."""
    sectores = (dr or {}).get("sectores") or []
    if not sectores:
        return None, "sin_sectores"
    sector = sectores[0]
    if piece.get("ambiente"):
        sector = next((s for s in sectores if str(s.get("id")) == str(piece["ambiente"])), None)
        if sector is None:
            return None, "sin_sectores"
    tramos = sector.setdefault("tramos", [])
    ptype = piece.get("type") or "encimera"
    try:
        largo = _m(piece.get("width_mm") or 0)
        segundo = _m(piece.get("depth_mm") or 0)
        qty = max(1, int(piece.get("quantity") or 1))
    except (TypeError, ValueError):
        return None, "medida_invalida"
    if largo <= 0:
        return None, "medida_invalida"
    label = str(piece.get("label") or "").strip()

    if ptype == "encimera":
        usados = {str(t.get("id")) for s in sectores for t in s.get("tramos") or []}
        n = len(tramos) + 1
        while f"manual_{n}" in usados:
            n += 1
        new_id = f"manual_{n}"
        ancho = segundo or DEFAULT_ANCHO_M
        tramos.append({
            "id": new_id,
            "descripcion": label or f"Tramo adicional {new_id}",
            "largo_m": {"valor": largo, "status": "CONFIRMADO", "opus": None, "sonnet": None},
            "ancho_m": {"valor": ancho, "status": "CONFIRMADO", "opus": None, "sonnet": None},
            "m2": {"valor": round(largo * ancho, 2), "status": "CONFIRMADO", "opus": None, "sonnet": None},
            "zocalos": [], "frentin": [], "regrueso": [],
            "quantity": qty, "_manual": True,
        })
        return new_id, None

    if ptype not in ("zocalo", "alzada", "faldon"):
        return None, "tipo_invalido"
    if not tramos:
        return None, "sin_tramos"
    tramo = tramos[-1]
    alto = segundo or DEFAULT_ALTO_M
    entry = {"lado": "trasero", "ml": largo, "alto_m": alto, "status": "CONFIRMADO",
             "quantity": qty, "_manual": True}
    if label:
        entry["nombre"] = label
    tid = str(tramo.get("id") or "")
    if ptype == "faldon":
        entry["lado"] = "frente"
        tramo.setdefault("frentin", []).append(entry)
        return f"{tid}-f{len(tramo['frentin'])}", None
    if ptype == "alzada":
        entry["tipo"] = "alzada"
    tramo.setdefault("zocalos", []).append(entry)
    return f"{tid}-z{len(tramo['zocalos'])}", None


def remove_piece(dr: dict, piece_id: str) -> str | None:
    hit = _find(dr, piece_id)
    if hit is None:
        return "pieza_no_encontrada"
    kind, tramo, lst, idx, _obj = hit
    if kind == "tramo":
        for sector in dr.get("sectores") or []:
            if tramo in (sector.get("tramos") or []):
                sector["tramos"] = [t for t in sector["tramos"] if t is not tramo]
                return None
        return "pieza_no_encontrada"
    lst.pop(idx)
    return None
