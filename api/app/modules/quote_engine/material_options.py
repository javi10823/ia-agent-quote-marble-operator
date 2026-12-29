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

# Lo eliminado que una opción copió de la base: así, si en la base se deshace, en la opción también.
_DE_LA_BASE = "lineas_eliminadas_de_la_base"

_OPCION = re.compile(r"(?i)opci[oó]n\s*(?:n[°º.]?\s*)?\d+\s*[:\-–]\s*")
# Claves del despiece/contexto que cada opción hereda para que su pantalla muestre lo mismo.
_HEREDADAS = (
    "dual_read_result", "verified_measurements", "verified_context", "verified_context_analysis",
    "context_analysis_pending", "brief_analysis", "brief_original", "dual_read_planilla_m2",
    "dual_read_crop_label", "project_source", "ambiente", "mo_quitados",  # la opción tampoco cobra lo sacado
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
        nombre = re.split(
            r"[\n;]|\.\s|\s[-–]\s|,\s*(?=(?:con|sin|z[oó]calo|pileta|anafe|colocaci|flete|plazo)\b)",
            t[m.end():fin], flags=re.I,
        )[0]
        nombre = re.sub(r"\s+", " ", nombre).strip(" ,.;:_-–")
        if nombre and nombre.lower() not in {o.lower() for o in out}:
            out.append(nombre)
    return _solo_materiales(out) if len(out) >= 2 else []


_NO_ES_MATERIAL = re.compile(
    r"(?i)^\s*(?:con|sin|contado|cuotas?|\d|a\s+(?:definir|confirmar)|a\s+elecci[oó]n|efectivo|transferencia)\b|\b(?:cuotas?|z[oó]calos?)\s*$"
)


def _solo_materiales(nombres: list[str]) -> list[str]:
    ok = [n for n in nombres if not _NO_ES_MATERIAL.search(n)]
    return ok if len(ok) >= 2 else []


def options_from_material_field(value: str | None) -> list[str]:
    """Campo «Material» del Contexto con varias opciones: «A / B / C», «A; B», o «opción 1: A, opción 2: B».

    La coma NO separa (los nombres la usan: «Granito Gris Mara, 20 mm»). Menos de 2 => [].
    """
    v = str(value or "")
    por_opcion = detect_option_materials(v)
    if por_opcion:
        return por_opcion
    if "(" in v:  # «Silestone (cocina) / Granito (lavadero)»: materiales por sector, no alternativas
        return []
    out: list[str] = []
    for parte in re.split(r"\s+/\s+|;|\||\n", v):
        parte = re.sub(r"\s+", " ", parte).strip(" ,.;:_-–")
        if not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3}", parte):
            continue
        if parte and parte.lower() not in {o.lower() for o in out}:
            out.append(parte)
    return _solo_materiales(out)


def context_material_values(obj) -> list[str]:
    """Valores de las filas «Material» del contexto (detectado o confirmado), busque donde busque."""
    found: list[str] = []
    if isinstance(obj, dict):
        if str(obj.get("field", "")).strip().lower() == "material" and obj.get("value"):
            found.append(str(obj["value"]))
        for v in obj.values():
            found += context_material_values(v)
    elif isinstance(obj, list):
        for v in obj:
            found += context_material_values(v)
    return found


def detect_all_options(brief_text: str | None, notas: str | None, breakdown: dict | None) -> list[str]:
    """Opciones desde el brief, las notas del plano o el Contexto (confirmado primero: manda lo que el operador editó)."""
    bd = breakdown or {}
    for fuente in (bd.get("verified_context_analysis"), bd.get("context_analysis_pending")):
        vals = context_material_values(fuente)
        for val in vals:
            ops = options_from_material_field(val)
            if ops:
                return ops
        if vals and fuente is bd.get("verified_context_analysis"):
            return []  # el operador confirmó UN material en el Contexto: no se multiplican presupuestos
    return detect_option_materials("\n".join([brief_text or "", notas or ""]))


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
    # Cada opción es un material más del MISMO ambiente: sigue a los que ya hay (para que la letra sea la que sigue).
    amb_base = base_breakdown.get("ambiente") if isinstance(base_breakdown.get("ambiente"), dict) else None
    siguiente = 0
    if amb_base:
        hermanos = (await db.execute(select(Quote.quote_breakdown).where(Quote.comparison_group_id == gid))).scalars().all()
        siguiente = max([int((amb_base or {}).get("orden_material") or 0)] + [
            int(((b or {}).get("ambiente") or {}).get("orden_material") or 0)
            for b in hermanos if isinstance(b, dict) and ((b.get("ambiente") or {}).get("clave") == amb_base.get("clave"))]) + 1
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
            continue  # resolvió a un material que ya está cotizado: no es «no procesada»
        seen.add(_norm(mat))
        bd = dict(res)
        if res.get("lineas_eliminadas"):
            bd[_DE_LA_BASE] = list(res["lineas_eliminadas"])
        for k in _HEREDADAS:
            if k in base_breakdown and k not in bd:
                bd[k] = copy.deepcopy(base_breakdown[k])
        from app.modules.quote_engine.calc_preserva import preservar_claves_pedido
        preservar_claves_pedido(bd, base_breakdown)  # la opción nace con el plazo, zócalo… del pedido
        if amb_base:
            bd["ambiente"] = {**{k: v for k, v in amb_base.items() if k != "elegir_material"}, "orden_material": siguiente}
            siguiente += 1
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


async def resync_option_quotes(
    db: AsyncSession, base: Quote, inputs: dict, base_breakdown: dict, *, calculate: Callable[[dict], dict],
) -> int:
    """Si se recalcula la base (medidas, pileta, zócalos), las opciones en BORRADOR se recalculan con lo mismo.

    Las que ya tienen PDF o salieron de borrador no se tocan. Devuelve cuántas se actualizaron. No hace commit.
    """
    hijas = (await db.execute(
        select(Quote).where(Quote.comparison_group_id == base.id, Quote.id != base.id)
    )).scalars().all()
    n = 0
    for h in hijas:
        if h.status != QuoteStatus.DRAFT or h.pdf_url or not h.material:
            continue
        # Con ediciones propias de la opción (cualquier cambio que no sea una resincronización) no se pisa.
        if any(isinstance(e, dict) and e.get("action") != "resync_opciones" for e in (h.change_history or [])):
            continue
        hbd = h.quote_breakdown if isinstance(h.quote_breakdown, dict) else {}
        if hbd.get("verified_context_analysis") != base_breakdown.get("verified_context_analysis") \
                and "verified_context_analysis" in hbd:
            continue  # el operador confirmó otro Contexto en esta opción
        calc_in = copy.deepcopy(inputs)
        calc_in["material"] = h.material
        try:
            res = calculate(calc_in)
        except Exception:  # noqa: BLE001
            continue
        if not res.get("ok"):
            continue
        bd = dict(res)
        for k in _HEREDADAS:
            if k in base_breakdown and k not in bd:
                bd[k] = copy.deepcopy(base_breakdown[k])
        if isinstance(hbd.get("ambiente"), dict):
            bd["ambiente"] = hbd["ambiente"]  # la opción conserva SU lugar dentro del ambiente (no el de la base)
        from app.modules.quote_engine.calc_preserva import preservar_claves_pedido
        preservar_claves_pedido(bd, hbd)  # y lo que ya tenía de su pedido (plazo, zócalo…)
        from app.modules.quote_engine.calc_edit import CLAVE_ELIMINADAS, volver_a_eliminar, without_edits
        de_la_base = list(res.get(CLAVE_ELIMINADAS) or [])
        antes = set(hbd.get(_DE_LA_BASE) or [])  # lo que heredó la última vez
        ahora = list(hbd.get(CLAVE_ELIMINADAS) or [])
        restauradas = antes - set(ahora)  # las deshizo en esta opción
        propias = [i for i in ahora if i not in antes]
        eliminadas = list(dict.fromkeys([*(i for i in de_la_base if i not in restauradas), *propias]))
        if de_la_base or eliminadas:
            bd = dict(without_edits(bd))
            volver_a_eliminar(bd, {CLAVE_ELIMINADAS: eliminadas})
            bd[_DE_LA_BASE] = de_la_base
        h.quote_breakdown = bd
        h.total_ars = bd.get("total_ars")
        h.total_usd = bd.get("total_usd")
        h.change_history = list(h.change_history or []) + [{"action": "resync_opciones"}]
        n += 1
    return n
