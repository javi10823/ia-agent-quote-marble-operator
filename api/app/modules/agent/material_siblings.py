"""Un presupuesto por material cuando el brief de texto pide varios.

El presupuesto que el operador está viendo se queda con la PRIMERA sección. Las demás se crean acá,
cada una con su propio brief (chips + lo común de la obra + su sector), su despiece y su contexto,
enlazadas a la misma obra (`parent_quote_id`). Así todo lo que sigue (guards, cálculo, PDF) trabaja
sobre un brief de un solo material.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.brief_splitter import Split

logger = logging.getLogger(__name__)


async def _build_one(
    split: Split, i: int, base: dict, *, parse_card: Callable[..., Awaitable], build_context: Callable[..., Awaitable],
    extract_info: Callable[[str], dict], cfg: dict,
) -> dict | None:
    section = split.secciones[i]
    text = split.section_text(i)
    info = extract_info(text)
    obra_explicita = bool(re.search(r"(?i)\b(obra|proyecto)\s*:", text or ""))
    project = (
        (info.get("project") if obra_explicita else None) or section.nombre or info.get("project") or base.get("project") or ""
    )
    material = info.get("material") or section.material
    card = await parse_card(text, material or "", project)
    if not card:
        logger.warning("[material-siblings] sección %s sin medidas legibles", section.nombre)
        return None
    ctx_quote = {
        "client_name": info.get("client_name") or base.get("client_name"),
        "project": project,
        "material": material,
        "localidad": base.get("localidad"),
        "is_building": False,
    }
    # Alternativas («en A o en B»): el cliente elige UNA, así que cada presupuesto lleva su propio flete.
    card["flete_en_principal"] = split.textos is None
    context = await build_context(text, ctx_quote, card, cfg)
    return {"text": text, "card": card, "context": context, "client": ctx_quote["client_name"],
            "project": project, "material": material, "nombre": section.nombre}


async def create_material_siblings(
    db: AsyncSession, split: Split, base: dict, *, original_text: str,
    parse_card: Callable[..., Awaitable], build_context: Callable[..., Awaitable],
    extract_info: Callable[[str], dict], cfg: dict,
) -> tuple[list[dict], list[str]]:
    """Crea los presupuestos de las secciones 2..N. Devuelve (creados, secciones que no se pudieron armar).

    `base` = {id, client_name, project, localidad, source}. No hace commit: lo hace quien llama.
    """
    results = await asyncio.gather(
        *[
            _build_one(split, i, base, parse_card=parse_card, build_context=build_context,
                       extract_info=extract_info, cfg=cfg)
            for i in range(1, len(split.secciones))
        ],
        return_exceptions=True,
    )
    created: list[dict] = []
    failed: list[str] = []
    for i, res in enumerate(results, start=1):
        nombre = split.secciones[i].nombre or split.secciones[i].material
        if isinstance(res, Exception) or res is None:
            if isinstance(res, Exception):
                logger.warning("[material-siblings] falló la sección %s: %s", nombre, res)
            failed.append(nombre)
            continue
        qid = str(uuid.uuid4())
        db.add(Quote(
            id=qid,
            client_name=res["client"] or base.get("client_name") or "",
            project=res["project"],
            material=res["material"],
            localidad=base.get("localidad"),
            messages=[
                {"role": "user", "content": [{"type": "text", "text": res["text"]}]},
                {"role": "assistant", "content": f"__CONTEXT_ANALYSIS__{json.dumps(res['context'], ensure_ascii=False)}"},
            ],
            status=QuoteStatus.DRAFT,
            source=base.get("source") or "operator",
            parent_quote_id=base["id"],
            quote_kind="obra_material",
            quote_breakdown={
                "dual_read_result": res["card"],
                "context_analysis_pending": res["context"],
                "brief_original": original_text,
            },
        ))
        created.append({"id": qid, "material": res["material"], "nombre": res["nombre"]})
    return created, failed
