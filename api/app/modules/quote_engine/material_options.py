"""Opciones de material pedidas en el plano o el brief: un presupuesto POR opción.

«COTIZAR EN: opción 1: PURASTONE PRIMA, opción 2: PURASTONE blanco paloma, opción 3: TRAVERTINO»
=> tres presupuestos independientes (id, cálculo y PDF propios) con el MISMO despiece. Se agrupan
con `comparison_group_id` (NO con `parent_quote_id`: borrar uno no debe borrar los otros) y la
pantalla los muestra con el selector «Variantes» que ya existe.

Una opción cuyo material no está en el catálogo no se crea: se avisa y se sigue con las demás.
"""
from __future__ import annotations

import copy
import logging
import re
import uuid
from typing import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quote import Quote, QuoteStatus

logger = logging.getLogger(__name__)

_OPCION = re.compile(r"(?i)opci[oó]n\s*(?:n[°º.]?\s*)?\d+\s*[:\-–]\s*")
# Claves del despiece/contexto que cada opción hereda para que su pantalla muestre lo mismo.
_HEREDADAS = (
    "dual_read_result", "verified_measurements", "verified_context", "verified_context_analysis",
    "context_analysis_pending", "brief_analysis", "brief_original", "dual_read_planilla_m2",
    "dual_read_crop_label", "project_source",
)


def detect_option_materials(text: str | None) -> list[str]:
    """Materiales de «opción N: …» en el texto, en orden y sin repetir. Menos de 2 opciones => []."""
    t = text or ""
    ms = list(_OPCION.finditer(t))
    if len(ms) < 2:
        return []
    out: list[str] = []
    for i, m in enumerate(ms):
        fin = ms[i + 1].start() if i + 1 < len(ms) else len(t)
        nombre = re.split(r"[\n;]", t[m.end():fin])[0]
        nombre = re.sub(r"\s+", " ", nombre).strip(" ,.;:-–")
        if nombre and nombre.lower() not in {o.lower() for o in out}:
            out.append(nombre)
    return out if len(out) >= 2 else []


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


async def create_option_quotes(
    db: AsyncSession, base: Quote, inputs: dict, base_breakdown: dict, options: list[str],
    *, calculate: Callable[[dict], dict],
) -> tuple[list[dict], list[str]]:
    """Crea un presupuesto por opción distinta del actual. Devuelve (creados, no procesadas).

    `inputs` = lo que se le pasó a calculate_quote para `base`. No hace commit.
    """
    created: list[dict] = []
    skipped: list[str] = []
    base_mat = _norm(base_breakdown.get("material_name") or base.material)
    seen = {base_mat}
    # Materiales que el grupo ya tiene: reintentar nunca duplica.
    gid = base.comparison_group_id or base.id
    ya = (await db.execute(select(Quote.material).where(Quote.comparison_group_id == gid))).scalars().all()
    seen |= {_norm(m) for m in ya if m}
    for name in options:
        if _norm(name) in seen:
            continue
        calc_in = copy.deepcopy(inputs)
        calc_in["material"] = name
        try:
            res = calculate(calc_in)
        except Exception as e:  # noqa: BLE001
            logger.warning("[material-options] %s: %s", name, e)
            res = {"ok": False}
        if not res.get("ok"):
            skipped.append(name)
            continue
        mat = res.get("material_name") or name
        if _norm(mat) in seen:
            skipped.append(name)  # resolvió a un material que ya está cotizado
            continue
        seen.add(_norm(mat))
        bd = dict(res)
        for k in _HEREDADAS:
            if k in base_breakdown and k not in bd:
                bd[k] = copy.deepcopy(base_breakdown[k])
        qid = str(uuid.uuid4())
        db.add(Quote(
            id=qid, client_name=base.client_name, project=base.project, material=mat,
            localidad=base.localidad, colocacion=base.colocacion, pileta=base.pileta, anafe=base.anafe,
            total_ars=res.get("total_ars"), total_usd=res.get("total_usd"), quote_breakdown=bd,
            status=QuoteStatus.DRAFT, source=base.source, is_read=True,
            client_phone=base.client_phone, client_email=base.client_email,
            quote_kind="obra_material", comparison_group_id=base.comparison_group_id or base.id,
            messages=[], change_history=[],
        ))
        created.append({"id": qid, "material": mat})
    return created, skipped
