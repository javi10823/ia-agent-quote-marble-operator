import anthropic
import asyncio
import json
import base64
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import AsyncGenerator, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import update, select

from app.core.modelos import params_de_llamada, texto_de
from app.core.config import settings
from app.models.quote import Quote, QuoteStatus
from app.modules.observability import log_event as _audit
from app.modules.agent.discount_authority import wants_discount_removed
from app.modules.quote_engine.despiece_accuracy import guardar_lectura_ia
from app.modules.quote_engine.operator_negations import aplicar_negaciones, pileta_negada, simular_negaciones
from app.modules.agent.tools.catalog_tool import catalog_lookup, catalog_batch_lookup, check_stock, check_architect, get_ai_config
from app.modules.agent.tools.plan_tool import read_plan, save_plan_to_temp
from app.modules.agent.tools.document_tool import generate_documents
from app.modules.agent.tools.drive_tool import upload_to_drive
from app.modules.quote_engine.calculator import calculate_quote, list_pieces
from app.modules.quote_engine.pileta_tipo import es_integrada, habla_de_integrada, integrada_vigente
from app.modules.quote_engine.project_inference import is_placeholder_project
from app.modules.agent.tools.validation_tool import validate_despiece

BASE_DIR = Path(__file__).parent.parent.parent.parent

# Materials that MUST have merma
from app.core.company_config import get as _cfg
from app.core.company_config import sku_mano_de_obra as _sku_mano_de_obra
from app.core.company_config import max_paginas_plano as _max_paginas
from app.core.company_config import forma_pago_por_defecto as _forma_pago_defecto, plazo_por_defecto as _plazo_defecto
def _synthetic_materials():
    """Materiales sintéticos vigentes (config viva; antes era una constante al importar)."""
    return _cfg("materials.sinteticos", ["silestone", "dekton", "neolith", "puraprima", "purastone", "laminatto"])


# update_quote: qué campos puede tocar el LLM. Los montos y el material NUNCA:
# salen de calculate_quote (determinístico). Un total escrito acá quedaba en la
# columna sin que ningún cálculo lo respaldara.
UPDATE_QUOTE_COLUMN_FIELDS = frozenset({"client_name", "project", "status"})
UPDATE_QUOTE_BREAKDOWN_FIELDS = frozenset({"delivery_days"})
UPDATE_QUOTE_COMPUTED_FIELDS = frozenset({"total_ars", "total_usd", "material"})


def _operator_text(conversation_history, current_user_message: str) -> str:
    """Todo lo que escribió el operador (historial + mensaje actual)."""
    parts: list[str] = []
    for m in conversation_history or []:
        if m.get("role") != "user":
            continue
        c = m.get("content", "")
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and b.get("type") == "text":
                    parts.append(b.get("text", ""))
    parts.append(current_user_message or "")
    return " ".join(parts)


def _textos_op_lista(conversation_history, current_user_message: str) -> list[str]:
    """Mensajes del operador en orden (el actual al final), uno por elemento."""
    out: list[str] = []
    for m in conversation_history or []:
        if m.get("role") != "user":
            continue
        c = m.get("content", "")
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, list):
            out.extend(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    out.append(current_user_message or "")
    return out


def _check_update_quote_fields(updates: dict) -> dict | None:
    """Devuelve un error `{"ok": False, ...}` si `updates` trae campos no
    permitidos; None si todo está bien."""
    allowed = UPDATE_QUOTE_COLUMN_FIELDS | UPDATE_QUOTE_BREAKDOWN_FIELDS
    computed = sorted(
        k for k in updates if k in UPDATE_QUOTE_COMPUTED_FIELDS and updates[k] is not None
    )
    if computed:
        return {
            "ok": False,
            "error": (
                f"update_quote no puede modificar {computed}: son resultado del "
                "cálculo. Para cambiar material, piezas o MO usar calculate_quote "
                "o patch_quote_mo."
            ),
        }
    unknown = [k for k in updates if k not in allowed and updates[k] is not None]
    if unknown:
        return {
            "ok": False,
            "error": (
                f"Campos no soportados por update_quote: {unknown}. "
                f"Permitidos: {sorted(allowed)}. Para cambios de despiece/MO "
                "usar calculate_quote o patch_quote_mo."
            ),
        }
    return None


def _validate_quote_data(qdata: dict) -> tuple[list[str], list[str]]:
    """Pre-flight checklist before PDF generation. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []

    # PR #432 — modo products_only: el operador pidió cotización
    # solo de pileta/bacha sin material/MO/instalación. Sin este
    # skip, los 3 checks de abajo (material, sectors, mo_items)
    # rebotan generate_documents → operador escribe "Confirmo" y
    # nunca llega al PDF. Ya pasó tres veces hoy (PRs #427/#431):
    # `validate_despiece` del validation_tool.py también requirió
    # skips simétricos. Este es el preflight independiente del
    # `validate_despiece`. Bug DYSCON 29/04/2026 turno 2.
    if qdata.get("_quote_mode") == "products_only":
        # Mínimo set de checks que SÍ aplican en products_only:
        # cliente presente, total no zero, sinks no vacío.
        if not qdata.get("client_name"):
            errors.append("Falta nombre del cliente")
        if not qdata.get("total_ars") and not qdata.get("total_usd"):
            errors.append("Totales en $0 — verificar cálculo")
        if not qdata.get("sinks"):
            errors.append("products_only sin sinks/productos definidos")
        # Delivery vague replacement (legítimo en este modo también).
        _VAGUE_DELIVERY_PO = {"", "a confirmar", "a convenir", "n/a", "n/d", "-", "—", "."}
        _current_delivery_po = (qdata.get("delivery_days") or "").strip()
        if _current_delivery_po.lower() in _VAGUE_DELIVERY_PO:
            try:
                _cfg_raw = json.loads((BASE_DIR / "catalog" / "config.json").read_text(encoding="utf-8"))
                qdata["delivery_days"] = _cfg_raw.get("delivery_days", {}).get("display", "30 dias desde la toma de medidas")
            except Exception:
                qdata["delivery_days"] = "30 dias desde la toma de medidas"
        return errors, warnings

    # ── Errors (block generation) ──
    if not qdata.get("client_name"):
        errors.append("Falta nombre del cliente")
    if not qdata.get("material_name"):
        errors.append("Falta material")
    # PR #36 — también reemplazar valores "vagos" como 'A confirmar',
    # 'A CONVENIR', 'N/A', '-' con el plazo del config. Antes solo se
    # reemplazaba cuando estaba vacío, pero el LLM a veces pasaba
    # 'A confirmar' cuando no estaba seguro → terminaba en el PDF.
    _VAGUE_DELIVERY = {"", "a confirmar", "a convenir", "n/a", "n/d", "-", "—", "."}
    _current_delivery = (qdata.get("delivery_days") or "").strip()
    if _current_delivery.lower() in _VAGUE_DELIVERY:
        try:
            _cfg_raw = json.loads((BASE_DIR / "catalog" / "config.json").read_text(encoding="utf-8"))
            qdata["delivery_days"] = _cfg_raw.get("delivery_days", {}).get("display", "30 dias desde la toma de medidas")
        except Exception:
            qdata["delivery_days"] = "30 dias desde la toma de medidas"
    if not qdata.get("total_ars") and not qdata.get("total_usd"):
        errors.append("Totales en $0 — verificar cálculo")
    sectors = qdata.get("sectors", [])
    if not sectors or not any(s.get("pieces") for s in sectors):
        errors.append("Sin piezas definidas")
    if not qdata.get("mo_items"):
        errors.append("Sin ítems de mano de obra")

    # ── Warnings (alert but allow) ──
    mat = (qdata.get("material_name") or "").lower()
    merma = qdata.get("merma") or {}

    # Negro Brasil NEVER has merma
    if "negro brasil" in mat and merma.get("aplica"):
        warnings.append("Negro Brasil NUNCA lleva merma — verificar")

    # Synthetic materials SHOULD have merma
    if any(s in mat for s in _synthetic_materials()) and not merma.get("aplica"):
        warnings.append(f"Material sintético ({qdata.get('material_name')}) debería llevar merma")

    # MO items with $0 price
    for mo in qdata.get("mo_items", []):
        if mo.get("unit_price", 0) == 0 and mo.get("description"):
            warnings.append(f"MO ítem '{mo['description']}' tiene precio $0")

    # Check if pileta was likely requested but missing from MO
    mo_descriptions = " ".join(m.get("description", "").lower() for m in qdata.get("mo_items", []))
    sinks = qdata.get("sinks", [])
    has_pileta_in_quote = (
        "pileta" in mo_descriptions or "pegado" in mo_descriptions
        or "johnson" in mo_descriptions or len(sinks) > 0
    )
    if not has_pileta_in_quote:
        warnings.append("No hay pileta/bacha en el presupuesto — verificar si el operador la pidió")

    return errors, warnings


def _validate_plan_pieces(pieces: list[dict]) -> list[str]:
    """PR #25 — validar piezas de list_pieces cuando hay plano adjunto.

    Enforza tipado + coherencia dimensional para evitar los errores típicos
    de lectura de planos:
    - confundir vista en elevación de mesada con pieza de material aparte
    - confundir zócalo con mesada chica
    - confundir alzada con zócalo alto

    PR #54: hard gate adicional contra drift del modelo — si Valentina agrega
    zócalos con alto=0.05 exacto (default silencioso sin leer plano ni
    preguntar al operador), bloquear con error explícito. Ver rules/
    plan-reading.md §REGLA — ZÓCALOS AMBIGUOS.

    Retorna lista de mensajes de error; vacía si todo OK.
    Gated a has_plan en el caller — briefs de texto puro NO pasan por acá.
    """
    errors: list[str] = []
    if not isinstance(pieces, list) or not pieces:
        return errors

    has_any_zocalo = False
    zocalo_altos: list[float] = []
    for idx, p in enumerate(pieces):
        if not isinstance(p, dict):
            errors.append(f"Pieza #{idx}: formato inválido")
            continue
        desc = p.get("description", f"pieza #{idx}")
        tipo = (p.get("tipo") or "").strip().lower()
        largo = p.get("largo") or 0
        prof = p.get("prof") or 0
        alto = p.get("alto") or 0

        if not tipo:
            errors.append(
                f"'{desc}': falta el campo `tipo` (mesada/zocalo/alzada/frentin). "
                "Cuando hay plano adjunto el tipo es obligatorio."
            )
            continue

        if tipo == "mesada":
            if prof and prof < 0.30:
                errors.append(
                    f"'{desc}' marcada como mesada pero prof={prof} < 0.30 m. "
                    "Puede ser un zócalo mal tipado — releer el plano."
                )
            if alto and alto > 0.15:
                errors.append(
                    f"'{desc}' marcada como mesada pero alto={alto} > 0.15 m "
                    "(una mesada no tiene campo `alto`, solo prof)."
                )
        elif tipo == "zocalo":
            has_any_zocalo = True
            if alto:
                zocalo_altos.append(float(alto))
            if not alto:
                errors.append(
                    f"'{desc}' marcada como zócalo pero falta `alto`. "
                    "Un zócalo se mide como largo (ml) × alto."
                )
            elif alto > 0.60:
                # PR #42 — límite subido de 0.15 a 0.60. Existen zócalos
                # tipo splashback de hasta 50 cm (baños penitenciarios,
                # lavaderos industriales). Solo rechazar si > 60 cm (ahí
                # sí es alzada o revestimiento, no zócalo).
                errors.append(
                    f"'{desc}' marcada como zócalo pero alto={alto} > 0.60 m. "
                    "Ese alto ya corresponde a alzada/revestimiento, no a zócalo."
                )
            if prof and prof >= 0.30:
                errors.append(
                    f"'{desc}' marcada como zócalo pero prof={prof} ≥ 0.30 m. "
                    "Un zócalo no tiene profundidad — releer el plano."
                )
        elif tipo == "alzada":
            if alto and alto < 0.30:
                errors.append(
                    f"'{desc}' marcada como alzada pero alto={alto} < 0.30 m. "
                    "Una alzada es una pieza vertical de material (≥ 30 cm)."
                )
        elif tipo == "frentin":
            if alto and alto > 0.30:
                errors.append(
                    f"'{desc}' marcada como frentín pero alto={alto} > 0.30 m. "
                    "Un frentín típico tiene 5–15 cm. Si es más alto, revisar."
                )
        else:
            errors.append(
                f"'{desc}': tipo '{tipo}' inválido. "
                "Válidos: mesada, zocalo, alzada, frentin."
            )

    # PR #54 — Hard gate contra drift del prompt: si TODOS los zócalos tienen
    # alto=0.05 exacto (default silencioso), asumimos que Valentina no leyó
    # el alto del plano ni preguntó al operador. Bloquear y forzar
    # re-lectura/pregunta.
    #
    # El default 5cm solo es legítimo cuando:
    #   - el plano no muestra NINGÚN alto y
    #   - el operador lo confirmó explícitamente
    # Como el validator no puede saber si preguntó, adoptamos la regla
    # conservadora: "alto=0.05 exacto en ≥1 zócalo y plano adjunto" ⇒ error.
    # Para los casos legítimos, Valentina puede pasar un alto ligeramente
    # distinto (ej: 0.050 con 3+ decimales es el valor real, no el default)
    # o actualizar tras confirmación del operador.
    if zocalo_altos and all(round(a, 4) == 0.05 for a in zocalo_altos):
        errors.append(
            "⛔ ZÓCALOS CON ALTO=0.05 (DEFAULT). El plano no mostró el alto "
            "explícito (leyenda H=Xcm, cota 0.05-0.50m en borde, o rotulado) "
            "y no registrás haber preguntado al operador. Antes de seguir: "
            "(1) releer el plano buscando H=Xcm / cotas de alto en bordes; "
            "(2) si no hay, PREGUNTAR al operador '¿Lleva zócalos? Alto y "
            "contra qué paredes'. Una vez confirmado, re-emitir con ese valor. "
            "Ver rules/plan-reading.md §REGLA — ZÓCALOS AMBIGUOS."
        )

    return errors


REPARTO_YA_TRABAJADO = ("Este pedido ya tiene presupuestos confirmados o emitidos, uno por material: no lo vuelvo a "
                        "leer para no pisarlos. Para un plano nuevo, empezá un presupuesto nuevo.")


async def _leer_hoja(
    db, quote_id: str, draw_bytes: bytes, *, crop_label: str, planilla_m2, cotas_text, extracted_cota_values,
    extracted_cotas, user_message: str, plan_hash: str, plan_notas, plan_texto: str, plan_pagina,
) -> tuple[dict | None, bytes, list[str], list[dict]]:
    """Lee UNA hoja del plano. Devuelve (lectura o None si no se pudo, imagen ya enderezada, avisos, chunks)."""
    import json as _json
    from app.modules.quote_engine.dual_reader import dual_read_crop

    chunks: list[dict] = []
    _avisos: list[str] = []
    _de_respaldo = False
    _plan_hash = plan_hash
    _dual_enabled = get_ai_config().get("dual_read_enabled", True)
    _multi_crop_enabled = get_ai_config().get("multi_crop_enabled", False)
    _dual_result = None
    # Plano sin texto (foto/escaneado): una lectura visual corta transcribe
    # las cotas y los m² impresos; el lector asigna roles y el código chequea.
    _sin_texto = not extracted_cota_values
    _plan_areas: list[float] = []
    _plan_notas: list[str] = []
    _sp_debug: dict = {}
    if _sin_texto and not extracted_cotas:
        # Fotos y escaneos pueden venir girados: se endereza antes de leer (si no, los
        # números se leen dados vuelta, ej. «62» como «29»). El resto del flujo usa la
        # imagen ya derecha.
        from app.modules.quote_engine.plan_orientation import exif_upright, upright
        draw_bytes = exif_upright(draw_bytes)
        _err_giro: list[str] = []
        draw_bytes, _giro = await upright(draw_bytes, errores=_err_giro)
        if _err_giro:
            _avisos.append(
                f"No se pudo chequear si el plano está derecho ({lectura_fallas.motivo_llano(_err_giro[0])}). "
                "Si las medidas salen raras, subí la foto derecha."
            )
        if _giro:
            chunks.append({"type": "action", "content": f"🔄 Plano girado {_giro}° para leerlo derecho"})
        from app.modules.quote_engine.vision_cotas import transcribe_cotas
        _err_cotas: list[str] = []
        _vis_cotas, _plan_areas = await transcribe_cotas(draw_bytes, notas_out=_plan_notas, errores=_err_cotas)
        if _err_cotas:  # sin números pero sin error (croquis, render) no es una falla
            _de_respaldo = True
            _avisos.append(
                "No se pudieron leer las medidas escritas en el plano "
                f"({lectura_fallas.motivo_llano(_err_cotas[0])}): verificá cada pieza contra el plano."
            )
        if _vis_cotas:
            extracted_cotas = _vis_cotas
            extracted_cota_values = [c.value for c in _vis_cotas]
            logging.info(
                f"[vision-cotas] {len(_vis_cotas)} cotas, m2 impresos={_plan_areas}"
            )
    # Plano con cotas (transcriptas de una foto o de la capa de texto de un PDF sin
    # planilla): se arman las piezas con esas cotas (o sumas de ellas) y se valida
    # contra los m² impresos. Si no sirve, sigue el lector de siempre. En PDFs con
    # texto rinde más que el de recortes (banco: Mastrodicasa, COT_01, mesada-1).
    _pdf_con_texto = not _sin_texto and crop_label == "plano" and planilla_m2 is None
    if extracted_cota_values and (_sin_texto or _pdf_con_texto):
        from app.modules.quote_engine.scanned_plan_pieces import acceptable, propose_pieces
        _sp = await propose_pieces(
            draw_bytes, extracted_cota_values, _plan_areas, user_message, debug=_sp_debug,
            notas=_plan_notas if _sin_texto else (plan_notas or []),
        )
        if acceptable(_sp, _plan_areas):
            _dual_result = _sp
            logging.info("[scanned-pieces] despiece armado desde cotas transcriptas")
        else:
            if _sp_debug.get("error"):
                _de_respaldo = True
                _avisos.append(
                    f"Falló el primer lector del plano ({lectura_fallas.motivo_llano(_sp_debug['error'])}): "
                    "las piezas las leyó el de respaldo."
                )
            _sp_debug["descartado"] = True
            logging.info(f"[scanned-pieces] descartado: {str(_sp_debug)[:400]}")
    # Multi-crop path (fase 1: topología global + fase 2: medidas por región).
    # Feature flag apagado por default; cuando se enciende, cae al pipeline
    # legacy si la fase global falla (sin resultado o timeout).
    _multi_vacio = None  # lectura por regiones sin ninguna medida: queda si nada más funciona
    if _multi_crop_enabled and _dual_result is None:
        _falla_multi = None
        try:
            from app.modules.quote_engine.multi_crop_reader import read_plan_multi_crop
            _multi_result = await read_plan_multi_crop(
                draw_bytes,
                cotas=extracted_cotas or [],
                brief_text=user_message,
                plan_hash=_plan_hash,
                quote_id=quote_id,
                db=db,
            )
            if _multi_result.get("todas_las_regiones_fallaron"):
                _multi_vacio = _multi_result
                _falla_multi = "no pudo medir ninguna mesada"
            elif not _multi_result.get("error"):
                _dual_result = _multi_result
                logging.info(f"[multi-crop] used multi_crop pipeline, source={_multi_result.get('source')}")
            else:
                _falla_multi = lectura_fallas.motivo_llano(_multi_result.get("error"))
                logging.warning(
                    f"[multi-crop] failed ({_multi_result.get('error')}) — "
                    "fallback to legacy dual_read pipeline"
                )
        except Exception as _e_mc:
            logging.warning(f"[multi-crop] exception ({_e_mc}) — fallback to legacy")
            _falla_multi = lectura_fallas.motivo_llano(_e_mc)
        if _falla_multi:
            _de_respaldo = True
            _avisos.append(f"Falló el lector por regiones ({_falla_multi}): se probó con el de respaldo.")

    # Legacy dual_read path (Sonnet + Opus fallback), usado cuando
    # multi-crop está off o devolvió error.
    if _dual_result is None:
        _dual_result = await dual_read_crop(
            draw_bytes,
            crop_label=crop_label,
            planilla_m2=planilla_m2,
            dual_enabled=_dual_enabled,
            cotas_text=cotas_text,
            brief_text=user_message,
        )
    if _dual_result.get("error"):
        logging.warning(f"[dual-read] Error: {_dual_result.get('error')}")
        if _multi_vacio is None:
            _motivo = lectura_fallas.motivo_llano(
                _dual_result.get("opus_error") or _dual_result.get("sonnet_error") or _dual_result["error"]
            )
            _avisos.append(
                f"No se pudo leer el plano ({_motivo}). Cargá las piezas a mano o volvé a subirlo."
            )
            return None, draw_bytes, _avisos, chunks
        _dual_result = _multi_vacio
    if _de_respaldo:
        lectura_fallas.marcar_dudoso(_dual_result)
    for _aviso in _avisos:
        lectura_fallas.avisar(_dual_result, _aviso)
    for _aviso in _dual_result.get(lectura_fallas.CLAVE_AVISOS) or []:
        chunks.append({"type": "action", "content": f"⚠️ {_aviso}"})
    try:
        from app.modules.quote_engine import plano_ambientes
        if plano_ambientes.activo():
            from app.modules.quote_engine.notas_servicios import decodificar_cid
            # un PDF con texto trae sus notas en `plan_notas`; una foto, en `_plan_notas`
            _sueltos = [decodificar_cid(str(n)) for n in [*(plan_notas or []), *_plan_notas]]
            plano_ambientes.separar_sectores(_dual_result, plan_pagina, _sueltos, [user_message or ""])
    except Exception:  # noqa: BLE001 — sin separar queda como antes
        logging.exception(f"[plano-ambientes] {quote_id}")
    # Aviso de progreso: lo que se leyó (se ve en el panel del paso 1).
    try:
        _sects = _dual_result.get("sectores") or []
        _tramos = sum(len(sc.get("tramos") or []) for sc in _sects)
        if _tramos:
            chunks.append({
                "type": "action",
                "content": f"🧩 Leí {_tramos} tramo{'s' if _tramos != 1 else ''} en {len(_sects)} sector{'es' if len(_sects) != 1 else ''}",
            })
    except Exception:  # noqa: BLE001 — el aviso nunca debe romper la lectura
        pass

    # Anchor validator — rechaza medidas que el VLM emitió sin respaldo
    # en el text layer del PDF. Caso Bernardi: "1.75" y "2.35" inventados
    # (no existen en las cotas extraídas con pdfplumber). Quedan marcadas
    # UNANCHORED y el operador las corrige con dbl-click en la card.
    if not _sin_texto and plan_notas:
        from app.modules.quote_engine.notas_servicios import decodificar_cid
        _dual_result["notas_texto_plano"] = [decodificar_cid(str(n)) for n in plan_notas]
    try:
        from app.modules.quote_engine.precarga_rotulo import leer_rotulo
        _rotulo = leer_rotulo([plan_texto] if plan_texto else _plan_notas)
        if plan_pagina:  # celda por celda: «Cliente: … Obra: …» en un mismo renglón salen separados
            _celdas = leer_rotulo(plan_pagina.get("renglones"))
            _rotulo.update({k: v for k, v in _celdas.items() if k in ("client_name", "project")})
        if _rotulo:
            _dual_result["rotulo_plano"] = _rotulo
    except Exception:  # noqa: BLE001 — sin rótulo se completa a mano, como antes
        logging.exception(f"[precarga-rotulo] {quote_id}")
    if _sin_texto:
        # Foto o PDF escaneado: sin cotas de texto. Se avisa en el despiece.
        _dual_result["sin_texto_en_plano"] = True
        if _plan_areas:
            _dual_result["plan_areas_m2"] = _plan_areas
        if _plan_notas:
            _dual_result["notas_del_plano"] = _plan_notas
        if extracted_cota_values:
            _dual_result["cotas_leidas_por_vision"] = list(extracted_cota_values)
        if _sp_debug.get("descartado"):
            _dual_result["armado_escaneado_descartado"] = _sp_debug
    # Respaldo: cotas del plano + medidas escritas en el brief.
    from app.modules.quote_engine.brief_measures import brief_measures_m
    _brief_vals = brief_measures_m(user_message)
    _anchor_vals = list(extracted_cota_values or []) + _brief_vals
    if _anchor_vals:
        try:
            from app.modules.quote_engine.plan_anchor_validator import annotate_anchoring
            if extracted_cota_values and _brief_vals:
                _src = "las cotas del plano ni en el brief"
            elif _brief_vals:
                _src = "las medidas del brief"
            else:
                _src = "las cotas del plano"
            annotate_anchoring(_dual_result, _anchor_vals, source=_src)
            _un = sum(
                1 for s in _dual_result.get("sectores") or []
                for t in s.get("tramos") or []
                for f in ("largo_m", "ancho_m")
                if (t.get(f) or {}).get("status") == "UNANCHORED"
            )
            if _un:
                logging.info(
                    f"[dual-read] anchor validator flagged {_un} unanchored "
                    f"fields ({len(extracted_cota_values or [])} cotas, {len(_brief_vals)} del brief)"
                )
        except Exception as _e_av:
            logging.warning(f"[dual-read] anchor validator failed (non-fatal): {_e_av}")
    try:
        from app.modules.quote_engine import origen_cotas
        origen_cotas.anotar(_dual_result, extracted_cotas)
    except Exception:  # noqa: BLE001 — es solo un registro: la lectura sigue igual
        logging.exception(f"[origen-cotas] {quote_id}")

    return _dual_result, draw_bytes, _avisos, chunks


async def _run_dual_read(
    db,
    quote_id: str,
    draw_bytes: bytes,
    *,
    crop_label: str = "plano",
    planilla_m2: float | None = None,
    cotas_text: str | None = None,
    extracted_cota_values: list[float] | None = None,
    extracted_cotas: list | None = None,  # list[Cota] — optional full objects for multi-crop
    user_message: str = "",
    plan_filename: str = "",
    plan_hash: str | None = None,
    plan_notas: list[str] | None = None,  # textos del plano con texto (leyendas: zócalo, faldón…)
    plan_texto: str = "",  # todo el texto del PDF: de ahí salen cliente, obra y material
    plan_pagina: dict | None = None,  # texto por recuadro (`plano_ambientes.leer_pagina`); None en fotos y escaneos
    sin_leer: dict | None = None,  # lo adjunto que esta lectura no mira (`vigia.plano_sin_leer`)
    otras_hojas: list[dict] | None = None,  # páginas 2 en adelante (`varias_paginas.preparar`)
) -> tuple[bool, list[dict]]:
    """PR #55 — Corre dual_read sobre cualquier plano y devuelve chunks SSE.

    Antes: dual_read solo corría cuando había tabla de Planilla de Cómputo
    parseada (_planilla_data con table_x0 > 0). Imágenes sueltas y PDFs sin
    planilla se saltaban la card → operador perdía la verificación visual
    del Opus+Sonnet en la mayoría de casos residenciales.

    Esta helper centraliza el flujo para llamarse desde los 3 paths:
    (1) planilla PDF, (2) imagen suelta, (3) PDF sin planilla.

    Args:
        draw_bytes: bytes JPEG del plano a analizar. El caller debe
            rasterizar/convertir PNG/WebP/PDF antes de llamar.
        crop_label: etiqueta para el crop (ubicación de planilla si existe,
            sino "plano" / "cocina").
        planilla_m2: m² declarado por planilla si existe. None si no.
        cotas_text: texto de cotas pre-extraído del PDF (si aplica).

    Returns:
        (handled, chunks) donde:
            handled=True → el caller debe yield los chunks y return (turn done)
            handled=False → el caller sigue el flujo normal (Claude)
    """
    import json as _json
    import hashlib as _hashlib
    import time as _t_audit_dr
    chunks: list[dict] = []
    # Lo que falla durante la lectura: se muestra en el despiece.
    _avisos: list[str] = []
    _de_respaldo = False

    # Sprint 4 audit-text-only-instrumentation · Bug 2 fix (path: plan flow).
    # Antes: `_run_dual_read` corría vision + brief analyzer + context analyzer
    # + persistencia + return early SIN emitir log_event. Mismo gap que el
    # text-only flow (líneas 2725-2856) pero esta es la rama con plano.
    _dr_started_at = _t_audit_dr.monotonic()
    await _audit(
        db=db,
        event_type="dual_read.started",
        source="agent",
        summary=(
            f"Dual-read started · crop={crop_label} · planilla_m2={planilla_m2 or 'unknown'}"
        ),
        quote_id=quote_id,
        payload={
            "crop_label": crop_label,
            "planilla_m2": planilla_m2,
            "plan_filename": plan_filename,
            "has_cotas_text": bool(cotas_text),
        },
    )

    # PR #63 + #64 — dedup hash-based. El plan_bytes persiste entre turnos
    # (frontend lo re-envía con cada mensaje mientras la conversación tenga
    # un plano adjunto). Sin dedup, cada turno que el operador responda en
    # chat re-corre dual_read → card aparece N veces.
    #
    # PR #64: el hash debe computarse sobre los BYTES CRUDOS del plano
    # (plan_bytes que subió el operador), NO sobre draw_bytes (rasterizado
    # + re-encoded JPEG). Estas transformaciones pueden ser NO
    # deterministas (PIL quality, pdf2image, crop offset), y el hash
    # cambiaba turno a turno → cache miss → card re-aparece.
    #
    # Los callers pasan plan_hash computado sobre plan_bytes crudo. Si no
    # lo pasan, fallback a hashear draw_bytes (comportamiento PR #63).
    #
    # Lógica:
    #   1. Si existe dual_read_plan_hash en breakdown y coincide → SAME PLAN:
    #        - Si hay verified_context → operador ya confirmó, skip.
    #        - Si hay dual_read_result → re-emit (SSE retry / reload).
    #        - Sino → skip (dual_read corrió antes, estamos en follow-up).
    #   2. Si el hash cambió (o no existe) → NEW PLAN:
    #        - Limpiar state stale.
    #        - Correr dual_read fresh.
    #        - Guardar hash nuevo.
    _plan_hash = plan_hash or _hashlib.sha256(draw_bytes).hexdigest()[:16]
    try:
        _dr_check_q = await db.execute(select(Quote).where(Quote.id == quote_id))
        _dr_check_quote = _dr_check_q.scalar_one_or_none()
        _dr_bd = (_dr_check_quote.quote_breakdown or {}) if _dr_check_quote else {}
        _stored_hash = _dr_bd.get("dual_read_plan_hash")
        _same_plan = _stored_hash == _plan_hash
        _existing_dr = _dr_bd.get("dual_read_result")
        _already_confirmed = bool(
            _dr_bd.get("verified_context") or _dr_bd.get("measurements_confirmed")
        )
    except Exception:
        _dr_bd = {}
        _stored_hash = None
        _same_plan = False
        _existing_dr = None
        _already_confirmed = False

    # Case 1: same plan + already confirmed → follow-up chat, no card.
    if _same_plan and _already_confirmed:
        logging.info(
            f"[dual-read] skip (same plan, already confirmed) for {quote_id} "
            f"hash={_plan_hash}"
        )
        return (False, chunks)

    # Case 1b (PR #66) — compat retroactivo: quotes viejos que confirmaron
    # medidas ANTES de que existiera el hash no tienen `dual_read_plan_hash`
    # en breakdown. En esos casos, si ya hay verified_context, tratamos como
    # "mismo plano" porque esa es la intención — el operador ya verificó.
    # Guardamos el hash ahora para convertir el quote legacy a nuevo esquema.
    if _stored_hash is None and _already_confirmed:
        logging.info(
            f"[dual-read] legacy quote {quote_id} without hash + already "
            "confirmed → skip + backfill hash."
        )
        try:
            _bd_backfill = dict(_dr_bd)
            _bd_backfill["dual_read_plan_hash"] = _plan_hash
            await db.execute(
                update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd_backfill)
            )
            await db.commit()
        except Exception as _e_bf:
            logging.warning(f"[dual-read] Failed to backfill hash: {_e_bf}")
        return (False, chunks)

    # Case 2: same plan + we have a dual_read_result → SSE retry or reload.
    # Re-emit from DB instead of calling the API again.
    _has_valid_existing = (
        _same_plan and bool(_existing_dr) and not _existing_dr.get("error")
    )
    if _has_valid_existing:
        # Re-emit saved card + persist turn
        logging.info(f"[dual-read] re-emit saved result for quote {quote_id}")
        try:
            _um_q = await db.execute(select(Quote).where(Quote.id == quote_id))
            _um_quote = _um_q.scalar_one_or_none()
            if _um_quote:
                _user_entry = {
                    "role": "user",
                    "content": [{
                        "type": "text",
                        "text": (user_message or "").strip() or f"(adjuntó plano: {plan_filename})",
                    }],
                }
                # PR #379 — Persistir el JSON real de la card (no un marker
                # vacío). El frontend ya sabe renderizar `__DUAL_READ__<json>`
                # como card. Así al reabrir el quote el chat reconstruye el
                # estado real — no quedan placeholders crudos `_SHOWN_`.
                _asst_entry = {
                    "role": "assistant",
                    "content": f"__DUAL_READ__{_json.dumps(_existing_dr, ensure_ascii=False)}",
                }
                await db.execute(
                    update(Quote)
                    .where(Quote.id == quote_id)
                    .values(messages=list(_um_quote.messages or []) + [_user_entry, _asst_entry])
                )
                await db.commit()
        except Exception as _e:
            logging.warning(f"[dual-read] Failed to persist turn: {_e}")
        chunks.append({"type": "dual_read_result", "content": _json.dumps(_existing_dr, ensure_ascii=False)})
        chunks.append({"type": "done", "content": ""})
        return (True, chunks)

    # Case 3: new plan (hash differs or no previous hash) → fresh run.
    # Si había state stale de un plano previo (Paso 2, verified_context de
    # un upload anterior), lo limpiamos ANTES del fresh run.
    if _stored_hash and not _same_plan:
        logging.info(
            f"[dual-read] New plan upload on quote {quote_id} "
            f"(old hash={_stored_hash}, new hash={_plan_hash}) — clearing stale state."
        )
        try:
            _bd_cleaned = dict(_dr_bd)
            for _stale in (
                "verified_context", "verified_measurements", "measurements_confirmed",
                "dual_read_result", "material_name", "material_m2",
                "material_price_unit", "material_currency", "discount_amount",
                "discount_pct", "total_ars", "total_usd", "mo_items", "sectors",
                "sinks", "piece_details", "mo_discount_amount", "mo_discount_pct",
                "total_mo_ars", "sobrante_m2", "sobrante_total", "paso1_pieces",
                "paso1_total_m2", "lectura_fallida",
            ):
                _bd_cleaned.pop(_stale, None)
            if _already_confirmed:
                _bd_cleaned["plano_reemplazado"] = True
            await db.execute(
                update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd_cleaned)
            )
            await db.commit()
        except Exception as _e_clean:
            logging.warning(f"[dual-read] Failed to clean stale state: {_e_clean}")

    try:
        chunks.append({"type": "action", "content": "📐 Leyendo medidas del plano..."})

        _dual_result, draw_bytes, _av_hoja, _ch_hoja = await _leer_hoja(
            db, quote_id, draw_bytes, crop_label=crop_label, planilla_m2=planilla_m2, cotas_text=cotas_text,
            extracted_cota_values=extracted_cota_values, extracted_cotas=extracted_cotas, user_message=user_message,
            plan_hash=_plan_hash, plan_notas=plan_notas, plan_texto=plan_texto, plan_pagina=plan_pagina,
        )
        chunks += _ch_hoja
        _avisos += _av_hoja
        if otras_hojas:
            from app.modules.quote_engine.varias_paginas import juntar
            _hojas = [(1, _dual_result, plan_pagina)]
            for _h in otras_hojas:
                chunks.append({"type": "action", "content": f"📄 Leyendo la página {_h['pagina']}..."})
                _d = None
                if _h.get("draw_bytes"):
                    try:
                        _d, _img, _av, _ch = await _leer_hoja(
                            db, quote_id, _h["draw_bytes"], crop_label="plano", planilla_m2=None,
                            cotas_text=_h.get("cotas_text"), extracted_cota_values=_h.get("cota_values") or [],
                            extracted_cotas=_h.get("cotas") or [], user_message=user_message,
                            plan_hash=f"{_plan_hash}-p{_h['pagina']}", plan_notas=_h.get("notas") or [],
                            plan_texto=_h.get("texto") or "", plan_pagina=_h.get("plan_pagina"),
                        )
                        chunks += _ch
                        _avisos += [f"Página {_h['pagina']}: {a}" for a in _av if _d is None]
                    except Exception:  # noqa: BLE001 — una hoja que falla no tira las otras
                        logging.exception(f"[varias-paginas] {quote_id} página {_h['pagina']}")
                _hojas.append((_h["pagina"], _d, _h.get("plan_pagina")))
            _dual_result = juntar(_hojas)
        if _dual_result is None:
            await _anotar_lectura_fallida(db, quote_id, _avisos)
            chunks.append({"type": "action", "content": f"⚠️ {_avisos[-1]}"})
            return (False, chunks)

        # Pending questions — "preguntar antes de asumir". Si el brief no
        # menciona zócalos (u otros datos) y el plano tampoco los aclara,
        # emitimos preguntas que bloquean el Confirmar hasta que el operador
        # responda. Evita que Valentina asuma defaults silenciosos.
        try:
            from app.modules.quote_engine.pending_questions import detect_pending_questions
            # Cargamos snapshot del quote para que los detectores de campos
            # obligatorios (material, localidad) puedan ver datos ya salvos.
            _quote_snapshot = None
            from app.modules.agent.material_siblings import localidad_para_completar
            try:
                _pq_q = await db.execute(select(Quote).where(Quote.id == quote_id))
                _pq_quote = _pq_q.scalar_one_or_none()
                if _pq_quote:
                    _quote_snapshot = {
                        "material": _pq_quote.material,
                        "localidad": _pq_quote.localidad or localidad_para_completar(user_message, _pq_quote.client_name),
                        "client_name": _pq_quote.client_name,
                        "project": _pq_quote.project,
                    }
            except Exception:
                pass
            _pending = detect_pending_questions(user_message or "", _dual_result, quote=_quote_snapshot)
            if _pending:
                _dual_result["pending_questions"] = _pending
                logging.info(
                    f"[dual-read] {len(_pending)} pending question(s): "
                    f"{[q['id'] for q in _pending]}"
                )
        except Exception as _e_pq:
            logging.warning(f"[dual-read] pending_questions detection failed (non-fatal): {_e_pq}")

        # Las patas de la isla escritas en el plano o en el pedido se cargan solas.
        try:
            from app.modules.quote_engine.despiece_summary import cargar_patas_escritas
            _q_patas = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
            _dichos_patas = [
                m["content"] if isinstance(m.get("content"), str) else
                " ".join(b.get("text", "") for b in m.get("content") or [] if isinstance(b, dict))
                for m in (_q_patas.messages if _q_patas else None) or [] if m.get("role") == "user"
            ]
            cargar_patas_escritas(
                _dual_result, [t for t in [*_dichos_patas, user_message] if t and not t.startswith("[")]
            )
        except Exception:  # noqa: BLE001 — sin carga se pregunta, como antes
            logging.exception(f"[patas-escritas] {quote_id}")

        # Save crop for Opus retry
        try:
            from app.core.static import OUTPUT_DIR as _OUT
            _crop_dir = _OUT / quote_id
            _crop_dir.mkdir(parents=True, exist_ok=True)
            _crop_path = _crop_dir / "dual_read_crop.jpg"
            _crop_path.write_bytes(draw_bytes)
            _dual_result["_crop_path"] = str(_crop_path)
        except Exception as e:
            logging.warning(f"[dual-read] Failed to save crop: {e}")

        # PR G — gate: antes de emitir el dual_read_result al frontend,
        # chequeamos si tenemos "context confirmado". Si NO hay
        # verified_context_analysis guardado en el breakdown, primero
        # emitimos un chunk `context_analysis` (la card de análisis previa)
        # y guardamos el dual_read_result en DB para levantarlo cuando el
        # operador confirme el contexto.
        _context_already_confirmed = False
        _ck_quote = None
        _ck_bd: dict = {}
        try:
            _ck_q = await db.execute(select(Quote).where(Quote.id == quote_id))
            _ck_quote = _ck_q.scalar_one_or_none()
            _ck_bd = (_ck_quote.quote_breakdown or {}) if _ck_quote else {}
            _context_already_confirmed = bool(_ck_bd.get("verified_context_analysis"))
        except Exception as _e_ctx_q:
            logging.warning(f"[context-analysis] quote lookup failed: {_e_ctx_q}")

        if _ck_quote:
            try:
                from app.modules.agent.material_siblings import reparto_tocado
                if _no_releer := await reparto_tocado(db, _ck_quote):
                    chunks.append({"type": "text", "content": _no_releer})
                    chunks.append({"type": "done", "content": ""})
                    return (True, chunks)
            except Exception:  # noqa: BLE001
                logging.exception(f"[reparto-plano] {quote_id}")

        if not _context_already_confirmed:
            # Construir y emitir context_analysis
            try:
                from app.modules.quote_engine.context_analyzer import build_context_analysis
                _cfg_defaults = {
                    # sprint-4/zocalo-config-unification: leer del MISMO bloque
                    # (measurements.*) que edita /configuracion (#492). Antes leía
                    # de ai_engine.* vía get_ai_config → la key no existe ahí →
                    # caía SIEMPRE al fallback hardcodeado (bug financiero · cerrado #501).
                    "default_zocalo_height": _cfg("measurements.default_zocalo_height", 0.05),
                    "default_payment": _forma_pago_defecto(),
                    "default_delivery_days": _plazo_defecto(),
                }
                _ctx_quote = {
                    "client_name": _ck_quote.client_name if _ck_quote else None,
                    "project": _ck_quote.project if _ck_quote else None,
                    "material": _ck_quote.material if _ck_quote else None,
                    # La de defecto no tapa la que diga este pedido.
                    "localidad": (_ck_quote.localidad if _ck_quote and _ck_bd.get("localidad_source") != "defecto" else None),
                    "is_building": _ck_quote.is_building if _ck_quote else False,
                } if _ck_quote else None
                _context = await build_context_analysis(
                    user_message or "", _ctx_quote, _dual_result, _cfg_defaults
                )
                # Persistimos el dual_read_result en DB (para levantarlo al
                # confirmar contexto) pero NO lo emitimos aún al frontend.
                try:
                    _bd2 = dict(_ck_bd)
                    _bd2.pop(lectura_fallas.CLAVE_FALLIDA, None)
                    _bd2["dual_read_result"] = _dual_result
                    _bd2["dual_read_plan_hash"] = _plan_hash
                    guardar_lectura_ia(_bd2, _dual_result, _plan_hash, "plano")
                    _bd2["dual_read_planilla_m2"] = planilla_m2
                    _bd2["dual_read_crop_label"] = crop_label
                    _bd2.pop("plano_sin_leer", None)
                    if sin_leer:
                        _bd2["plano_sin_leer"] = sin_leer
                    _bd2["context_analysis_pending"] = _context
                    # Un pedido con plano también va a la pantalla por ambiente (antes caía en la vista vieja).
                    # Respeta la llave `vista_por_ambientes` de la config: apagada, el plano sigue con la pantalla de siempre.
                    from app.modules.quote_engine.context_requirements import vista_por_ambientes_activa as _vista_amb
                    if not _bd2.get("ambiente") and _vista_amb():
                        from app.modules.agent.material_siblings import ambiente_de_plano
                        _amb_plano = ambiente_de_plano(_dual_result)
                        if _amb_plano:
                            _bd2["ambiente"] = _amb_plano
                    # PR #374 — Persistir análisis crudo del brief para que
                    # el handler DUAL_READ_CONFIRMED arme commercial_attrs
                    # con precedencia brief > dual_read (sin re-correr
                    # analyze_brief que es una llamada LLM extra).
                    _brief_raw = _context.get("_brief_analysis_raw")
                    if _brief_raw:
                        _bd2["brief_analysis"] = _brief_raw
                    # PR #375 — Persistir temprano client_name / project /
                    # material / localidad en las columnas dedicadas de Quote
                    # para que el quote aparezca en el listado del dashboard
                    # desde el turno 1 (sin esperar al while loop de Claude).
                    # Antes: _run_dual_read hace return early con la card
                    # emitida, nunca llega al save del while loop donde
                    # corría `_extract_quote_info` — la columna `client_name`
                    # quedaba vacía aunque el breakdown tuviera el valor, y
                    # el filtro del listado (que consulta la columna) lo
                    # trataba como empty draft.
                    #
                    # Reglas:
                    # - Sólo completar columnas que están vacías ("" o None).
                    #   NO pisar valores previos del operador.
                    # - Sanitizar (trim, strip markdown, truncate 450 chars).
                    # - Tolerante a fallos: si `analysis` o `quote` no están,
                    #   se sigue igual (el comportamiento pre-#375).
                    _col_updates = _extract_column_updates_from_analysis(
                        _brief_raw or {}, _ck_quote,
                    )
                    # Sin localidad en el brief ni en el presupuesto: la de defecto de Configuración, marcada.
                    if _col_updates.get("localidad") and _bd2.get("localidad_source") == "defecto":
                        _bd2["localidad"] = _col_updates["localidad"]
                        _bd2.pop("localidad_source")
                    elif _ck_quote and not _col_updates.get("localidad") and not (_ck_quote.localidad or "").strip():
                        from app.modules.agent.material_siblings import localidad_para_completar
                        _loc_def = localidad_para_completar(user_message, _col_updates.get("client_name") or _ck_quote.client_name)
                        if _loc_def:
                            _col_updates["localidad"] = _loc_def
                            _bd2["localidad"] = _loc_def
                            _bd2["localidad_source"] = "defecto"
                    # Lo que ya está escrito en el plano o en el pedido se carga solo.
                    _antes = [
                        m["content"] if isinstance(m.get("content"), str) else
                        " ".join(b.get("text", "") for b in m.get("content") or [] if isinstance(b, dict))
                        for m in (_ck_quote.messages if _ck_quote else None) or [] if m.get("role") == "user"
                    ]
                    _dichos = [t for t in [*_antes, user_message] if t and not t.startswith("[")]
                    try:
                        from app.modules.quote_engine.precarga_rotulo import aplicar_rotulo
                        if _ck_quote:
                            _rot = dict(_dual_result.get("rotulo_plano") or {})
                            if any(_extract_quote_info(t).get("material") for t in _dichos):
                                _rot.pop("material", None)  # «cotizar en negro brasil»: manda lo que escribió el operador
                            aplicar_rotulo(_bd2, _col_updates, _ck_quote, _rot, _dichos,
                                           _brief_raw if isinstance(_brief_raw, dict) else None)
                    except Exception:  # noqa: BLE001
                        logging.exception(f"[precarga-rotulo] {quote_id}")
                    # El plazo del chip (o «Plazo:») también vale cuando el pedido entra con plano.
                    _pz_nuevo = _extract_quote_info(user_message or "").get("plazo")
                    _pz = _pz_nuevo or (None if _bd2.get("plazo") else next(
                        (p for t in reversed(_dichos) if (p := _extract_quote_info(t).get("plazo"))), None))
                    if _pz:
                        from app.modules.agent.material_siblings import poner_plazo_del_operador
                        poner_plazo_del_operador(_bd2, _pz)
                    from app.modules.quote_engine import plano_ambientes as _pa
                    if _bd2.get("ambiente") and _pa.activo() and _ck_quote:
                        try:  # lo que el operador contestó sobre una lectura anterior no se pierde al releer
                            from app.modules.agent.material_siblings import respuestas_del_reparto
                            _previas = await respuestas_del_reparto(db, _ck_quote)
                            if _previas:
                                _spa = {k: dict(v) for k, v in (_bd2.get("servicios_por_ambiente") or {}).items()}
                                for _k, _v in _previas.items():
                                    _spa.setdefault(_k, {}).update(_v)
                                _bd2["servicios_por_ambiente"] = _spa
                        except Exception:  # noqa: BLE001
                            logging.exception(f"[reparto-plano] {quote_id}")
                    if _bd2.get("ambiente"):
                        try:
                            from app.modules.quote_engine.precarga_plano import precargar
                            precargar(_bd2, _col_updates, _dichos)
                        except Exception:  # noqa: BLE001 — sin precarga se pregunta, como antes
                            logging.exception(f"[precarga-plano] {quote_id}")
                    # Project sugerido (cliente + material, o tipo de trabajo)
                    # si ni el brief ni el quote lo traen. Marcado "inferred".
                    from app.modules.quote_engine.project_inference import (
                        resolve_project_for_persist,
                    )
                    _brief_pj = _brief_raw if isinstance(_brief_raw, dict) else {}
                    _pj_res = resolve_project_for_persist(
                        _brief_pj,
                        current_project=_ck_quote.project if _ck_quote else None,
                        pending_project=_col_updates.get("project"),
                        client_name=(
                            _col_updates.get("client_name")
                            or (_ck_quote.client_name if _ck_quote else None)
                        ),
                        material=(
                            _col_updates.get("material")
                            or (_ck_quote.material if _ck_quote else None)
                        ),
                    ) if _ck_quote else None
                    if _pj_res:
                        _col_updates["project"] = _pj_res[0]
                        if _pj_res[1] == "inferred":
                            _bd2["project_source"] = "inferred"
                    # Materiales distintos por ambiente en el plano: un presupuesto por material.
                    if _ck_quote and _pa.activo() and _bd2.get("ambiente"):
                        try:
                            from app.modules.agent.material_siblings import crear_hermanos_de_plano
                            from app.modules.quote_engine.pending_questions import detect_pending_questions as _dpq

                            def _preguntas(card, material, _q=_ck_quote, _c=_col_updates):
                                return _dpq(user_message or "", card, quote={
                                    "material": material, "localidad": _c.get("localidad") or _q.localidad,
                                    "client_name": _c.get("client_name") or _q.client_name,
                                    "project": _c.get("project") or _q.project,
                                })

                            _bd2, _col_updates, _context, _n_presu = await crear_hermanos_de_plano(
                                db, _ck_quote, _bd2, _col_updates, _context, _dichos,
                                build_context=build_context_analysis, detect_questions=_preguntas, cfg=_cfg_defaults,
                            )
                            _dual_result = _bd2["dual_read_result"]
                            if _n_presu > 1:
                                chunks.append({"type": "action", "content":
                                               f"🧩 El plano tiene {_n_presu} materiales: armo un presupuesto por cada uno"})
                        except Exception:  # noqa: BLE001 — sin repartir queda un presupuesto, como antes
                            logging.exception(f"[reparto-plano] {quote_id}")
                    if _col_updates:
                        await db.execute(
                            update(Quote)
                            .where(Quote.id == quote_id)
                            .values(quote_breakdown=_bd2, **_col_updates)
                        )
                        logging.info(
                            f"[context-analysis] early column persist for "
                            f"{quote_id}: fields={list(_col_updates.keys())}"
                        )
                    else:
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd2)
                        )
                    await db.commit()
                    await _audit(
                        db=db,
                        event_type="quote_breakdown.mutated",
                        source="agent",
                        summary=(
                            "Breakdown mutated (dual_read) · keys=["
                            "dual_read_result,dual_read_plan_hash,context_analysis_pending,"
                            "brief_analysis]"
                        ),
                        quote_id=quote_id,
                        payload={
                            "path": "dual_read",
                            "mutated_keys": [
                                "dual_read_result",
                                "dual_read_plan_hash",
                                "dual_read_planilla_m2",
                                "dual_read_crop_label",
                                "context_analysis_pending",
                                *(["brief_analysis"] if _brief_raw else []),
                            ],
                            "column_updates": list(_col_updates.keys()) if _col_updates else [],
                        },
                    )
                except Exception as _e_px:
                    logging.warning(f"[context-analysis] persist pending failed: {_e_px}")
                await _audit(
                    db=db,
                    event_type="context_analysis.pending",
                    source="agent",
                    summary=(
                        f"Dual-read context pending · "
                        f"{len(_context.get('data_known') or [])} known · "
                        f"{len(_context.get('assumptions') or [])} assumptions · "
                        f"{len(_context.get('pending_questions') or [])} questions"
                    ),
                    quote_id=quote_id,
                    payload={
                        "path": "dual_read",
                        "data_known_count": len(_context.get("data_known") or []),
                        "assumptions_count": len(_context.get("assumptions") or []),
                        "pending_questions_count": len(_context.get("pending_questions") or []),
                    },
                )
                chunks.append({
                    "type": "context_analysis",
                    "content": _json.dumps(_context, ensure_ascii=False),
                })
                chunks.append({"type": "done", "content": ""})
                # Persistir el turno en messages (igual que Case 2 re-emit).
                # Sin esto, el fetchQuote post-stream no trae el turno y el
                # frontend re-renderea sin la card → aparece el retry spurio.
                try:
                    _user_entry = {
                        "role": "user",
                        "content": [{
                            "type": "text",
                            "text": (user_message or "").strip() or f"(adjuntó plano: {plan_filename})",
                        }],
                    }
                    # PR #379 — JSON real en el content (no `_SHOWN_` marker)
                    # para que el chat se reconstruya al reabrir el quote.
                    _asst_entry = {
                        "role": "assistant",
                        "content": f"__CONTEXT_ANALYSIS__{_json.dumps(_context, ensure_ascii=False)}",
                    }
                    if _ck_quote:
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                messages=list(_ck_quote.messages or []) + [_user_entry, _asst_entry]
                            )
                        )
                        await db.commit()
                except Exception as _e_pm:
                    logging.warning(f"[context-analysis] persist turn failed: {_e_pm}")
                logging.info(
                    f"[context-analysis] emitted for {quote_id}: "
                    f"{len(_context.get('data_known') or [])} known, "
                    f"{len(_context.get('assumptions') or [])} assumptions, "
                    f"{len(_context.get('pending_questions') or [])} questions"
                )
                # Sprint 4 audit-instrumentation-gap-fix · commit=True CRÍTICO.
                # Mismo bug que el path text-only: este event se emite después
                # del último `db.commit()` (línea 707), seguido por `return`
                # que cierra el generator. Sin commit=True, el event queda en
                # la transaction abierta y get_db() lo rollea al cerrar.
                await _audit(
                    db=db,
                    event_type="dual_read.completed",
                    source="agent",
                    summary="Dual-read completed (context emitted, awaiting operator review)",
                    quote_id=quote_id,
                    payload={"path": "dual_read", "exit": "context_emitted"},
                    elapsed_ms=int((_t_audit_dr.monotonic() - _dr_started_at) * 1000),
                    commit=True,
                )
                return (True, chunks)
            except Exception as _e_ctx:
                logging.warning(f"[context-analysis] build failed, fallback a dual_read_result: {_e_ctx}")
                # Fallback: si falla el context analyzer, emitimos dual_read
                # como antes para no romper el flow.

        chunks.append({"type": "dual_read_result", "content": _json.dumps(_dual_result, ensure_ascii=False)})

        # Persist in DB — SIEMPRE guardar hash + result para dedup en turnos
        # siguientes. Sin el hash, el próximo turno re-corre dual_read aunque
        # sea el mismo plano (bug observado: card aparecía N veces).
        try:
            _qr = await db.execute(select(Quote).where(Quote.id == quote_id))
            _q = _qr.scalar_one_or_none()
            if _q:
                _bd = dict(_q.quote_breakdown or {})
                _bd.pop(lectura_fallas.CLAVE_FALLIDA, None)
                _bd["dual_read_result"] = _dual_result
                # Copia de la lectura original de la IA: base para medir
                # cuánto corrige el operador (despiece_accuracy). Se renueva
                # solo si cambia el plano.
                guardar_lectura_ia(_bd, _dual_result, _plan_hash, "plano")
                _bd["dual_read_plan_hash"] = _plan_hash
                _bd["dual_read_planilla_m2"] = planilla_m2
                _bd["dual_read_crop_label"] = crop_label
                _bd.pop("plano_sin_leer", None)
                if sin_leer:
                    _bd["plano_sin_leer"] = sin_leer
                await db.execute(update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd))
                await db.commit()
        except Exception as e:
            logging.warning(f"[dual-read] Failed to save result: {e}")

        logging.info(
            f"[dual-read] Result sent: source={_dual_result.get('source')}, "
            f"review={_dual_result.get('requires_human_review')}"
        )

        # Persist turn
        try:
            _um_q2 = await db.execute(select(Quote).where(Quote.id == quote_id))
            _um_quote2 = _um_q2.scalar_one_or_none()
            if _um_quote2:
                _user_entry2 = {
                    "role": "user",
                    "content": [{
                        "type": "text",
                        "text": (user_message or "").strip() or f"(adjuntó plano: {plan_filename})",
                    }],
                }
                # PR #379 — JSON real en lugar de marker `_SHOWN_` vacío.
                _asst_entry2 = {
                    "role": "assistant",
                    "content": f"__DUAL_READ__{_json.dumps(_dual_result, ensure_ascii=False)}",
                }
                await db.execute(
                    update(Quote)
                    .where(Quote.id == quote_id)
                    .values(messages=list(_um_quote2.messages or []) + [_user_entry2, _asst_entry2])
                )
                await db.commit()
        except Exception as _e2:
            logging.warning(f"[dual-read] Failed to persist turn: {_e2}")

        chunks.append({"type": "done", "content": ""})
        return (True, chunks)

    except Exception as e:
        logging.error(f"[dual-read] Exception: {e}", exc_info=True)
        await _anotar_lectura_fallida(db, quote_id, [*_avisos, AVISO_PLANO_NO_LEIDO])
        return (False, chunks)


AVISO_PLANO_NO_LEIDO = "No se pudo leer el plano. Cargá las piezas a mano o volvé a subirlo."


async def _anotar_lectura_fallida(db, quote_id: str, avisos: list[str]) -> None:
    """Guarda que el plano no se pudo leer, para que se vea en el despiece."""
    try:
        q = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
        if q is None:
            return
        bd = dict(q.quote_breakdown or {})
        bd[lectura_fallas.CLAVE_FALLIDA] = list(avisos)
        await db.execute(update(Quote).where(Quote.id == quote_id).values(quote_breakdown=bd))
        await db.commit()
    except Exception:  # noqa: BLE001 — anotar la falla nunca corta el turno
        logging.exception(f"[dual-read] no se pudo anotar la lectura fallida de {quote_id}")


def _backfill_material_price_base(quotes_data: list[dict]) -> None:
    """Populate `material_price_base` on each quote dict from the catalog.

    The `generate_documents` tool schema doesn't expose this field to the
    LLM, so it arrives as None. The validator's IVA check skips silently
    if unit is also None, but warns ("Falta material_price_base") when
    unit is set but base isn't. We look up the material by name and copy
    the catalog's base price (USD or ARS) into the dict in-place.

    Mutates `quotes_data` in place. Safe to call idempotently — quotes
    that already carry `material_price_base` are skipped.
    """
    from app.modules.quote_engine.calculator import _find_material

    for qdata in quotes_data:
        if qdata.get("material_price_base"):
            continue
        mname = qdata.get("material_name", "")
        if not mname:
            continue
        try:
            mr = _find_material(mname)
        except Exception as exc:
            logging.warning(
                f"[material_price_base] catalog lookup crashed for {mname!r}: {exc}"
            )
            continue
        if not mr.get("found"):
            continue
        cur = (qdata.get("material_currency") or mr.get("currency", "")).upper()
        if cur == "USD":
            base = mr.get("price_usd_base")
        else:
            base = mr.get("price_ars_base")
        if not base:
            continue
        # Only backfill when the catalog base is *consistent* with the
        # price_unit the agent passed in. If they diverge (stale fixture,
        # manual override, ARS price drift), leave base unset so the
        # validator silently skips the IVA check rather than flipping it
        # from a warning into a hard error that blocks document generation.
        unit = qdata.get("material_price_unit")
        if unit is not None:
            import math as _math_ivc
            from app.core.company_config import get as _ivc
            _iva = _ivc("iva.multiplier", 1.21)
            expected = (
                _math_ivc.floor(base * _iva) if cur == "USD" else round(base * _iva)
            )
            if unit != expected:
                logging.warning(
                    f"[material_price_base] catalog base {base} × {_iva} = {expected} "
                    f"≠ passed unit {unit} for {mname!r} — skipping backfill"
                )
                continue
        qdata["material_price_base"] = base


_CALC_PRESERVED_KEYS = (
    "dual_read_result", "verified_measurements", "verified_context",
    "dual_read_planilla_m2", "dual_read_crop_label", "files_v2", "project_source",
    "lectura_fallida", "plano_sin_leer", "plano_reemplazado",
)


def _stash_prior_calcs(old_bd: dict | None, new_material: str) -> list[dict]:
    """Cálculos de OTROS materiales que un nuevo calculate_quote no debe perder.

    En borrador un segundo calculate_quote con otro material sobrescribe el
    breakdown del mismo quote. Sin esto, generate_documents de 2 materiales
    perdía el cálculo del primero (y quedaba a merced de los montos del LLM).
    Devuelve la lista a guardar en `quote_breakdown["_prior_calcs"]` (máx 5)."""
    if not isinstance(old_bd, dict):
        return []
    new_mat = (new_material or "").strip().upper()
    prior = [
        pc for pc in (old_bd.get("_prior_calcs") or [])
        if isinstance(pc, dict)
        and (pc.get("material_name") or "").strip().upper() != new_mat
    ]
    old_mat = (old_bd.get("material_name") or "").strip().upper()
    if old_mat and old_mat != new_mat and old_bd.get("total_ars") is not None:
        snap = {
            k: v for k, v in old_bd.items()
            if k not in _CALC_PRESERVED_KEYS and k != "_prior_calcs"
        }
        prior = [
            pc for pc in prior
            if (pc.get("material_name") or "").strip().upper() != old_mat
        ]
        prior.append(snap)
    return prior[-5:]


def _other_edificio_calcs(old_bd: dict | None, new_material: str) -> list[dict]:
    """Cálculos de edificio de OTROS materiales de la misma obra (el actual del
    quote si es otro material + los guardados en `_prior_calcs`), sin repetidos.
    Sirven para el 18 % sobre el total de la obra."""
    if not isinstance(old_bd, dict):
        return []
    new_mat = (new_material or "").strip().upper()

    def _same(m: str) -> bool:
        m = (m or "").strip().upper()
        return not m or m == new_mat or m in new_mat or new_mat in m

    pool = [old_bd] + [pc for pc in (old_bd.get("_prior_calcs") or []) if isinstance(pc, dict)]
    out: list[dict] = []
    seen: set[str] = set()
    for c in pool:
        mat = (c.get("material_name") or "").strip().upper()
        if _same(mat) or mat in seen or not c.get("is_edificio"):
            continue
        seen.add(mat)
        out.append(c)
    return out


def _match_calc_for_material(mat: str, candidates: list[dict]) -> dict | None:
    """Calc persistido para `mat`: primero nombre exacto; si no, substring
    solo cuando es único (evita "ZEUS" → "ZEUS SUEDE")."""
    exact = [c for c in candidates if (c.get("material_name") or "").strip().upper() == mat]
    if exact:
        return exact[0]
    partial = []
    for c in candidates:
        cmat = (c.get("material_name") or "").strip().upper()
        if cmat and (mat in cmat or cmat in mat):
            partial.append(c)
    return partial[0] if len(partial) == 1 else None


async def _canonicalize_quotes_data_from_db(
    quote_id: str, quotes_data: list[dict], db,
) -> list[str]:
    """Replace LLM-constructed fields with canonical calc_result from DB.

    The `generate_documents` tool schema lets the LLM build `sectors`,
    `piece_details`, `mo_items`, totals, etc. directly. This is risky:
    Valentina sometimes mangles labels (truncates descriptions, rounds
    largos, deduplicates pieces with same dim2 ignoring different
    largos). Each calculate_quote call persists its full result into
    quote.quote_breakdown — that's the deterministic source of truth.

    For each quote in `quotes_data`, look up the matching persisted
    calc_result (by material_name match) and override the visual /
    monetary fields with the canonical values. Identification fields
    (client_name, project, date, delivery_days) are left untouched.

    Mutates `quotes_data` in place. Devuelve los materiales SIN calc
    persistido: el llamador debe rechazarlos (los montos del LLM nunca van
    al PDF).
    """
    from sqlalchemy import select as _sqsel
    # Collect all candidate calc_results visible from this conversation:
    # the current quote + any sibling quotes for the same client.
    cur_res = await db.execute(_sqsel(Quote).where(Quote.id == quote_id))
    cur = cur_res.scalar_one_or_none()
    candidates: list[dict] = []
    if cur and isinstance(cur.quote_breakdown, dict):
        candidates.append(cur.quote_breakdown)
        # Cálculos de otros materiales cotizados antes en este mismo borrador.
        candidates.extend(
            pc for pc in (cur.quote_breakdown.get("_prior_calcs") or [])
            if isinstance(pc, dict)
        )
    if cur and cur.client_name:
        sib_res = await db.execute(
            _sqsel(Quote).where(Quote.client_name == cur.client_name)
        )
        for sib in sib_res.scalars().all():
            if sib.id == quote_id:
                continue
            if isinstance(sib.quote_breakdown, dict):
                candidates.append(sib.quote_breakdown)

    if not candidates:
        return [
            (q.get("material_name") or "").strip()
            for q in quotes_data
            if (q.get("material_name") or "").strip()
        ]

    unmatched: list[str] = []

    # Fields to copy verbatim from the canonical calc into the LLM dict.
    # These determine what the PDF/Excel renders.
    _VISUAL_FIELDS = (
        "sectors", "piece_details",
        "material_m2", "material_price_unit", "material_price_base",
        "material_total", "material_currency",
        "discount_pct", "discount_amount",
        "mo_items", "mo_discount_pct", "mo_discount_amount",
        "total_ars", "total_usd", "total_mo_ars",
        "sobrante_total",  # lo necesita _check_grand_total (total_usd = material + sobrante)
        "thickness_mm",
        # PR #41 — canonicalizar también el producto pileta.
        # Antes la LLM podía dejar `sinks` con una pileta fantasma que el
        # calc_result ya había eliminado (ej: operador dijo "sacar pileta"
        # pero la LLM olvidó limpiar sinks de su payload). El resultado
        # era PILETAS block en el PDF con producto que no estaba en la
        # quote recalculada.
        "sinks",
        # PR #424 — preservar el flag de modo en regeneraciones de PDF.
        # Sin esto, regenerar el PDF de un quote products_only viejo
        # haría que el render volviera al flujo normal y emitiera
        # bloque material vacío + MO inventada.
        "_quote_mode",
    )

    for qdata in quotes_data:
        mat = (qdata.get("material_name") or "").strip().upper()
        if not mat:
            continue
        best = _match_calc_for_material(mat, candidates)
        if not best:
            unmatched.append((qdata.get("material_name") or "").strip())
            continue
        for f in _VISUAL_FIELDS:
            if f in best and best[f] is not None:
                qdata[f] = best[f]
        logging.info(
            f"[canonical-sectors] Replaced LLM fields with canonical "
            f"calc_result for material {mat!r} in quote {quote_id}"
        )
    return unmatched


# ── BUILDING DETECTION (unified — delegates to edificio_parser) ──────────────

def _detect_building(user_message: str) -> bool:
    """Keyword-based building detection for system prompt selection.
    Uses detect_edificio() with empty tables as single source of truth.
    """
    try:
        from app.modules.quote_engine.edificio_parser import detect_edificio
        result = detect_edificio(user_message, [])
        return result["is_edificio"]
    except Exception:
        return False


# ── EXAMPLE SELECTION ────────────────────────────────────────────────────────

# Feature keywords → tags mapping for example selection
_FEATURE_TAGS = {
    # Material types
    "silestone": "silestone",
    "dekton": "dekton",
    "neolith": "neolith",
    "purastone": "purastone",
    "puraprima": "puraprima",
    "pura prima": "puraprima",
    "laminatto": "laminatto",
    "granito": "granito_importado",
    "negro brasil": "granito_importado",
    "gris mara": "granito_nacional",
    "negro boreal": "granito_nacional",
    # Work features
    "isla": "isla",
    "anafe": "anafe",
    "hornalla": "anafe",
    "pileta": "pileta_empotrada",
    "bacha": "pileta_empotrada",
    "apoyo": "pileta_apoyo",
    "johnson": "pileta_johnson",
    "alzada": "alzas",
    "alza": "alzas",
    "frentin": "faldon",
    "faldón": "faldon",
    "faldon": "faldon",
    "corte 45": "corte45",
    "inglete": "corte45",
    "zócalo": "zocalo",
    "zocalo": "zocalo",
    "toma": "tomas",
    "regrueso": "regrueso",
    "pulido": "pulido",
    "descuento": "descuento",
    "arquitecta": "descuento_arquitecta",
    "sobrante": "sobrante",
    # Context
    "edificio": "building",
    "departamento": "building",
    "baño": "pileta_apoyo",
    "toilette": "pileta_apoyo",
}


def _extract_features(user_message: str, is_building: bool) -> set:
    """Extract feature tags from user message for example matching."""
    text = user_message.lower()
    tags = set()
    if is_building:
        tags.add("building")
    else:
        tags.add("residential")
    for keyword, tag in _FEATURE_TAGS.items():
        if keyword in text:
            tags.add(tag)
    return tags


def _load_example_index() -> list:
    """Load examples/index.json once."""
    index_path = BASE_DIR / "examples" / "index.json"
    if not index_path.exists():
        return []
    import json
    with open(index_path) as f:
        return json.load(f)


_EXAMPLE_INDEX = _load_example_index()

# Pre-build a map of example ID → file path to avoid glob() on every request
_EXAMPLE_FILE_MAP: dict[str, Path] = {}
_examples_dir = BASE_DIR / "examples"
if _examples_dir.exists():
    for md_file in _examples_dir.glob("*.md"):
        _EXAMPLE_FILE_MAP[md_file.stem.split("-")[0] + "-" + md_file.stem.split("-")[1] if "-" in md_file.stem else md_file.stem] = md_file
    # Rebuild with proper ID matching from index
    _EXAMPLE_FILE_MAP.clear()
    for md_file in _examples_dir.glob("*.md"):
        for entry in _EXAMPLE_INDEX:
            if md_file.name.startswith(entry["id"]):
                _EXAMPLE_FILE_MAP[entry["id"]] = md_file
                break


# Examples already included in the cached stable block — skip them in dynamic selection
_CACHED_EXAMPLE_IDS = {"quote-013", "quote-003", "quote-004", "quote-010", "quote-030"}


def select_examples(user_message: str, is_building: bool, max_examples: int = None) -> list:
    if max_examples is None:
        max_examples = get_ai_config().get("max_examples", 1)
    """
    Select the most relevant examples based on tag overlap with the current case.
    Skips examples already in the cached stable block.
    Returns list of example file paths (sorted by relevance, most relevant first).
    """
    features = _extract_features(user_message, is_building)
    examples_dir = BASE_DIR / "examples"

    # Score each example by tag overlap — skip cached ones
    scored = []
    for entry in _EXAMPLE_INDEX:
        if entry["id"] in _CACHED_EXAMPLE_IDS:
            continue  # Already in stable cache, don't pay twice
        entry_tags = set(entry.get("tags", []))
        # ⛔ Context filter: edificio quotes must NOT pull residential examples,
        # and vice-versa. Cross-contamination causes the agent to invent data
        # (e.g. Ventus edificio rendered as "Alejandro particular").
        if is_building and ("particular" in entry_tags or "residential" in entry_tags):
            continue
        if not is_building and ("building" in entry_tags or "edificio" in entry_tags):
            continue
        overlap = len(features & entry_tags)
        # Bonus: exact material match
        material = entry.get("material", "").lower()
        if material and material in user_message.lower():
            overlap += 3
        scored.append((overlap, entry["id"], entry))

    # Sort by score descending, then by ID for stability
    scored.sort(key=lambda x: (-x[0], x[1]))

    # Pick top N, ensuring diversity (not all same material type)
    selected = []
    seen_materials = set()
    for score, eid, entry in scored:
        if len(selected) >= max_examples:
            break
        mat = entry.get("material", "")
        if len(selected) < 1 or mat not in seen_materials:
            selected.append(eid)
            seen_materials.add(mat)

    # Resolve to file paths using pre-built map (no filesystem glob)
    paths = []
    for eid in selected:
        if eid in _EXAMPLE_FILE_MAP:
            paths.append(_EXAMPLE_FILE_MAP[eid])

    logging.info(f"Example selection: features={features}, selected={selected}")
    return paths


# ── EXPLICIT REQUIREMENT DETECTION ────────────────────────────────────────────
# Scans all user messages for explicit requirements that MUST appear in the quote.
# Returns a reminder block injected at the END of the system prompt (recency bias).

_REQUIREMENT_PATTERNS: list[tuple[list[str], str, str]] = [
    # (keywords, requirement_id, human_label)
    (["bacha", "pileta", "sink", "compra la bacha", "compra bacha", "compra pileta", "la compra en", "la pide"], "pileta", "PILETA/BACHA — el operador pidió cotizar pileta. DEBE aparecer en el presupuesto. Si no se definió tipo, presupuestar Johnson por defecto."),
    (["anafe", "hornalla"], "anafe", "ANAFE — el operador mencionó anafe. Incluir agujero de anafe en MO."),
    (["zócalo", "zocalo"], "zocalo", "ZÓCALO — el operador mencionó zócalo. Incluir en piezas y MO."),
    (["frentín", "frentin"], "frentin", "FRENTÍN — el operador mencionó frentín. Incluir como pieza (suma m²) + FALDON/CORTE45 en MO."),
    (["regrueso"], "regrueso", "REGRUESO — el operador mencionó regrueso. Incluir REGRUESO por ml en MO."),
    (["pulido"], "pulido", "PULIDO — el operador mencionó pulido de cantos. Pasar pulido=true y pulido_ml (metros lineales que dijo el operador); el calculador agrega PUL/PUL2. Sin metros declarados NO se cobra: preguntarlos."),
    (["colocación", "colocacion", "con colocacion", "instalación", "instalacion"], "colocacion", "COLOCACIÓN — el operador pidió colocación. Incluir en MO."),
]


def _build_requirement_reminder(user_message: str, conversation_history: list | None) -> str | None:
    """Scan all user messages and build a reminder of explicit requirements."""
    # Collect all user text from conversation
    all_user_text = user_message.lower()
    if conversation_history:
        for msg in conversation_history:
            if msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, str):
                    all_user_text += " " + content.lower()
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            all_user_text += " " + block.get("text", "").lower()

    # Detect requirements
    detected = []
    for keywords, req_id, label in _REQUIREMENT_PATTERNS:
        if any(kw in all_user_text for kw in keywords):
            detected.append(label)

    if not detected:
        return None

    lines = "\n".join(f"- {d}" for d in detected)
    return (
        f"\n\n⚠️ RECORDATORIO — REQUERIMIENTOS EXPLÍCITOS DEL OPERADOR:\n"
        f"Los siguientes requerimientos fueron mencionados explícitamente en la conversación. "
        f"TODOS deben estar reflejados en el presupuesto. NO omitir ninguno.\n\n"
        f"{lines}\n\n"
        f"Si alguno de estos no está incluido en tu cálculo actual, DETENETE y agregalo antes de continuar."
    )




# ── SYSTEM PROMPT CACHE ───────────────────────────────────────────────────────
# Stable text (CONTEXT.md + core rules) doesn't change between requests.
# Cache in memory to avoid 6+ disk reads per request.
_stable_text_cache: str | None = None
_conditional_file_cache: dict[str, str] = {}


from app.modules.quote_engine import lectura_fallas
from app.modules.usage.registro import _PRECIOS_USD, _costo_usd_vuelta, registrar_uso, quote_id_actual  # noqa: E402,F401


def _usar_opus(needs_vision: bool, vuelta: int, vuelta_previa_visual: bool, despiece_confirmado: bool,
               ai_cfg: dict) -> bool:
    """Opus en la vuelta 0 con plano de dibujo, o después de una herramienta visual (read_plan).
    Con el despiece ya confirmado (verified_context) y `use_opus_after_despiece` en False, la
    vuelta 0 va con el modelo del agente: las medidas ya llegan como texto. Default True =
    comportamiento de siempre. Medido con scripts/bench_agente.py antes de cambiarlo."""
    if not (needs_vision and (vuelta == 0 or vuelta_previa_visual) and ai_cfg.get("use_opus_for_plans", True)):
        return False
    if vuelta == 0 and not vuelta_previa_visual and despiece_confirmado:
        return bool(ai_cfg.get("use_opus_after_despiece", True))
    return True


def _con_cache_en_historial(messages: list[dict]) -> list[dict]:
    """Marca el último bloque del último mensaje para que el historial entre en el caché de
    prompt (las vueltas siguientes lo leen a 0,1×). No cambia lo que ve el modelo. Usa un solo
    breakpoint: el system ya usa hasta 2 y el tope es 4."""
    if not messages:
        return messages
    ultimo = messages[-1]
    contenido = ultimo.get("content")
    if isinstance(contenido, str):
        if not contenido.strip():
            return messages
        bloques = [{"type": "text", "text": contenido}]
    elif isinstance(contenido, list) and contenido:
        bloques = [dict(b) if isinstance(b, dict) else b for b in contenido]
        if not isinstance(bloques[-1], dict) or bloques[-1].get("type") in ("thinking", "redacted_thinking"):
            return messages
    else:
        return messages
    bloques[-1] = {**bloques[-1], "cache_control": {"type": "ephemeral"}}
    return [*messages[:-1], {**ultimo, "content": bloques}]


def _get_stable_text_base() -> str:
    """Parte fija del prompt (CONTEXT.md + reglas + ejemplos), leída una vez. Lo que se edita en
    Configuración entra en `_get_stable_text()`, que se arma en cada pedido."""
    global _stable_text_cache
    if _stable_text_cache is not None:
        return _stable_text_cache

    context = (BASE_DIR / "CONTEXT.md").read_text(encoding="utf-8")
    rules_dir = BASE_DIR / "rules"
    core_files = [
        "calculation-formulas.md",
        "commercial-conditions.md",
        "materials-guide.md",
        "pricing-variables.md",
        "quote-process-general.md",
    ]
    core_rules = []
    for name in core_files:
        path = rules_dir / name
        if path.exists():
            core_rules.append(f"## {path.stem}\n\n{path.read_text(encoding='utf-8')}")

    # OPT-01: Include top 5 most universal examples in the cached block
    # These cover ~80% of cases and pay 10% price when cached vs full price as conditional
    core_rules.append(
        "## ⛔ NOTA SOBRE LOS EJEMPLOS ⛔\n\n"
        "Los ejemplos que siguen muestran SOLO el formato de salida correcto (tablas, estructura, orden de secciones). "
        "NO muestran el flujo de confirmación. **El flujo de 3 pasos de la REGLA #1 SIEMPRE aplica** — "
        "nunca calcular todo en un solo mensaje como muestran estos ejemplos. "
        "Primero piezas + m² → esperar confirmación → después precios + MO → esperar confirmación → después generar docs."
    )
    _CACHED_EXAMPLES = ["quote-013", "quote-003", "quote-004", "quote-010", "quote-030"]
    examples_dir = BASE_DIR / "examples"
    for eid in _CACHED_EXAMPLES:
        matches = list(examples_dir.glob(f"{eid}*.md"))
        if matches:
            core_rules.append(f"## Ejemplo: {matches[0].stem}\n\n{matches[0].read_text(encoding='utf-8')}")

    _stable_text_cache = "\n\n---\n\n".join([context] + core_rules)
    logging.info(f"System prompt stable text cached ({len(_stable_text_cache)} chars, includes 5 core examples)")
    return _stable_text_cache


def _con_divisor_vivo(texto: str) -> str:
    """El «÷1.05» de edificios que escriben las reglas se cambia por el divisor vigente
    (`building.divisor_mano_de_obra`). Con el valor de siempre el texto queda idéntico."""
    from app.core.company_config import divisor_mano_de_obra_edificio
    d = divisor_mano_de_obra_edificio()
    if d == 1.05:
        return texto
    return re.sub(r"(?<![\d.])1\.05(?!\d)", f"{d:g}", texto)


def _get_stable_text() -> str:
    """Prompt estable: la parte fija + lo vigente de Configuración (plazo y divisor de edificios)."""
    plazo = _cfg("delivery_days.display", None) or "30 dias desde la toma de medidas"
    bloque = (f"## Valores actuales de Configuración\n\n- **Plazo de entrega default:** {plazo}\n"
              "- SIEMPRE usar este valor cuando el operador no especifica plazo. NUNCA inventar otro.")
    return _con_divisor_vivo(_get_stable_text_base()) + "\n\n---\n\n" + bloque


def _read_cached_file(path) -> str:
    """Read file with in-memory cache."""
    key = str(path)
    if key not in _conditional_file_cache:
        _conditional_file_cache[key] = path.read_text(encoding="utf-8")
    return _conditional_file_cache[key]


def build_system_prompt(has_plan: bool = False, is_building: bool = False, user_message: str = "", conversation_history: list | None = None) -> list:
    """
    Build system prompt as a list of content blocks with cache_control.
    Stable core content is cached in memory + Anthropic prompt cache (5 min TTL).
    """
    stable_text = _get_stable_text()
    rules_dir = BASE_DIR / "rules"

    # Conditional content — loaded based on context
    conditional_parts = []

    if is_building:
        bldg_path = rules_dir / "quote-process-buildings.md"
        if bldg_path.exists():
            conditional_parts.append(f"## {bldg_path.stem}\n\n{_con_divisor_vivo(_read_cached_file(bldg_path))}")

    if has_plan:
        # PR #25 — plan-reader-v1.md es el prompt canónico de lectura de
        # planos (4 pasadas, placa vs zócalo ml, esquinas L/U sin doble
        # superficie, OCR rules, output JSON). Se incluye SIEMPRE antes
        # que el legacy plan-reading.md para que el agente use las nuevas
        # reglas como source of truth.
        reader_v1 = rules_dir / "plan-reader-v1.md"
        if reader_v1.exists():
            conditional_parts.append(f"## plan-reader-v1\n\n{_read_cached_file(reader_v1)}")
        plan_path = rules_dir / "plan-reading.md"
        if plan_path.exists():
            conditional_parts.append(f"## {plan_path.stem}\n\n{_read_cached_file(plan_path)}")

    # Examples — select 2 most relevant (5 core examples already in stable block)
    example_paths = select_examples(user_message, is_building, max_examples=2)
    for ep in example_paths:
        conditional_parts.append(f"## Ejemplo: {ep.stem}\n\n{_read_cached_file(ep)}")

    # Build system content blocks with cache_control on stable block
    blocks = [
        {
            "type": "text",
            "text": stable_text,
            "cache_control": {"type": "ephemeral"},
        },
    ]

    if conditional_parts:
        conditional_text = "\n\n---\n\n".join(conditional_parts)
        blocks.append({
            "type": "text",
            "text": conditional_text,
        })

    # ── Requirement reminder — scan ALL user messages for explicit requests ──
    reminder = _build_requirement_reminder(user_message, conversation_history)
    if reminder:
        blocks.append({"type": "text", "text": reminder})

    stable_chars = len(stable_text)
    cond_chars = sum(len(p) for p in conditional_parts)
    logging.info(
        f"System prompt blocks: {len(blocks)}, "
        f"stable chars: {stable_chars}, "
        f"conditional chars: {cond_chars}, "
        f"total chars: {stable_chars + cond_chars}"
    )
    return blocks


# ── TOOL DEFINITIONS ──────────────────────────────────────────────────────────

TOOLS = [
    {"name": "list_pieces", "description": "PASO 1 OBLIGATORIO: lista piezas con formato correcto + total m². Usar SIEMPRE en Paso 1 para mostrar piezas. Zócalos salen en ml. El total incluye zócalos. ⛔ Cuando hay plano (imagen/PDF adjunto), cada pieza DEBE llevar `tipo`: mesada/zocalo/alzada/frentin — ver plan-reader-v1.md.", "input_schema": {"type": "object", "properties": {"pieces": {"type": "array", "items": {"type": "object", "properties": {"description": {"type": "string"}, "largo": {"type": "number"}, "prof": {"type": "number"}, "alto": {"type": "number"}, "tipo": {"type": "string", "enum": ["mesada", "zocalo", "alzada", "frentin"], "description": "Tipo de pieza. OBLIGATORIO cuando hay plano adjunto. Opcional en briefs de texto puro."}}, "required": ["description", "largo"]}}}, "required": ["pieces"]}},
    {"name": "catalog_lookup", "description": "Busca precio de 1 SKU en catálogo.", "input_schema": {"type": "object", "properties": {"catalog": {"type": "string"}, "sku": {"type": "string"}}, "required": ["catalog", "sku"]}},
    {"name": "catalog_batch_lookup", "description": "Busca múltiples SKUs. Preferir sobre catalog_lookup para 2+.", "input_schema": {"type": "object", "properties": {"queries": {"type": "array", "items": {"type": "object", "properties": {"catalog": {"type": "string"}, "sku": {"type": "string"}}, "required": ["catalog", "sku"]}}}, "required": ["queries"]}},
    {"name": "check_stock", "description": "Verifica retazos en stock.", "input_schema": {"type": "object", "properties": {"material_sku": {"type": "string"}}, "required": ["material_sku"]}},
    {"name": "check_architect", "description": "Verifica si cliente es arquitecta con descuento.", "input_schema": {"type": "object", "properties": {"client_name": {"type": "string"}}, "required": ["client_name"]}},
    {"name": "read_plan", "description": "AUXILIAR — zoom táctico en zonas de un plano. NO usar para análisis inicial (usá visión nativa sobre el PDF/imagen adjunto). Solo para: cotas chicas, detalles ilegibles, subregiones específicas. LÍMITE: máximo 2 crops por llamada. Si necesitás más, analizá los primeros 2 y después llamá de nuevo.", "input_schema": {"type": "object", "properties": {"filename": {"type": "string"}, "crop_instructions": {"type": "array", "maxItems": 2, "items": {"type": "object", "properties": {"label": {"type": "string"}, "x1": {"type": "integer"}, "y1": {"type": "integer"}, "x2": {"type": "integer"}, "y2": {"type": "integer"}}}}}, "required": ["filename"]}},
    {"name": "generate_documents", "description": "Genera PDF+Excel. 1 quote por material.", "input_schema": {"type": "object", "properties": {"quotes": {"type": "array", "items": {"type": "object", "properties": {"client_name": {"type": "string"}, "project": {"type": "string"}, "date": {"type": "string"}, "delivery_days": {"type": "string"}, "material_name": {"type": "string"}, "material_m2": {"type": "number"}, "material_price_unit": {"type": "number"}, "material_currency": {"type": "string", "enum": ["USD", "ARS"]}, "discount_pct": {"type": "number"}, "sectors": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "pieces": {"type": "array", "items": {"type": "string"}}}}}, "sinks": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "quantity": {"type": "integer"}, "unit_price": {"type": "number"}}}}, "mo_items": {"type": "array", "items": {"type": "object", "properties": {"description": {"type": "string"}, "quantity": {"type": "number"}, "unit_price": {"type": "number"}, "total": {"type": "number"}}}}, "total_ars": {"type": "number"}, "total_usd": {"type": "number"}}, "required": ["client_name", "material_name"]}}}, "required": ["quotes"]}},
    {"name": "update_quote", "description": "Actualiza client_name/project/status/delivery_days en DB sin recalcular. NO modifica montos ni material: para cambios estructurales (piezas/MO/material) usar calculate_quote.", "input_schema": {"type": "object", "properties": {"quote_id": {"type": "string"}, "updates": {"type": "object", "properties": {"client_name": {"type": "string"}, "project": {"type": "string"}, "status": {"type": "string", "enum": ["draft", "validated", "sent"]}, "delivery_days": {"type": "string", "description": "Plazo/demora — ej: '30 días', '60 días', '4 meses'. Se persiste en quote_breakdown.delivery_days. Para cambiar SOLO la demora sin re-cotizar, usar este campo (no llamar a calculate_quote)."}}}}, "required": ["quote_id", "updates"]}},
    {"name": "calculate_quote", "description": "Calcula m², MO, totales. SIEMPRE usar para cálculos.", "input_schema": {"type": "object", "properties": {"client_name": {"type": "string"}, "project": {"type": "string"}, "material": {"type": "string"}, "pieces": {"type": "array", "items": {"type": "object", "properties": {"description": {"type": "string"}, "largo": {"type": "number"}, "prof": {"type": "number"}, "alto": {"type": "number"}, "quantity": {"type": "integer", "description": "Cantidad de unidades físicas de esta pieza (para edificios con tipologías repetidas). Default 1 si no se pasa."}, "m2_override": {"type": "number", "description": "Usar SOLO cuando el operador declara el m² de la pieza en una Planilla de Cómputo (ej: edificios con valores pre-calculados que incluyen zócalos/frentes). Si se pasa, el calculador NO computa largo×prof — usa directamente este valor. No activar 'fallback de profundidades inversas'."}}, "required": ["description", "largo"]}}, "localidad": {"type": "string"}, "colocacion": {"type": "boolean"}, "is_edificio": {"type": "boolean"}, "pileta": {"type": "string", "enum": ["empotrada_cliente", "empotrada_johnson", "apoyo", "integrada", "integrada_recta", "integrada_a45", "integrada_desague_oculto"]}, "pileta_qty": {"type": "integer"}, "pileta_integradas": {"type": "object", "description": "Integradas además de `pileta`: {recta|a45|desague_oculto: n}"}, "pileta_sku": {"type": "string"}, "pileta_modelos": {"type": "array", "description": "Solo con 2+ modelos de pileta: [{sku, quantity}]", "items": {"type": "object", "properties": {"sku": {"type": "string"}, "quantity": {"type": "integer"}}, "required": ["sku", "quantity"]}}, "anafe": {"type": "boolean"}, "anafe_qty": {"type": "integer", "description": "Cantidad de anafes (para edificios con N tipologías). Default 1."}, "frentin": {"type": "boolean"}, "frentin_ml": {"type": "number"}, "regrueso": {"type": "boolean"}, "regrueso_ml": {"type": "number"}, "inglete": {"type": "boolean"}, "pulido": {"type": "boolean"}, "pulido_ml": {"type": "number", "description": "Metros lineales de pulido de cantos, declarados por el operador. Sin esto, pulido=true no cobra nada."}, "tomas_qty": {"type": "integer", "description": "Agujeros de toma corriente. REQUIERE alzada en pieces + pedido explícito del operador ('Agujero de toma × N'). NO inferir por anafe/zócalo/revestimiento. Sin alzada el calculator lo ignora con warning."}, "skip_flete": {"type": "boolean", "description": "true SOLO si el cliente retira en fábrica. Default false — siempre cobrar flete."}, "flete_qty": {"type": "integer", "description": "Cantidad de fletes declarada por el operador (ej: '× 5 fletes'). Override del cálculo automático. Usar SOLO cuando el operador lo dice explícito en el enunciado."}, "plazo": {"type": "string"}, "discount_pct": {"type": "number"}, "mo_discount_pct": {"type": "number", "description": "Descuento comercial % sobre MO (excluye flete). Usar SOLO si operador lo pide explícito (ej: '5% sobre MO')."}}, "required": ["client_name", "project", "material", "pieces", "localidad", "plazo"]}},
    {"name": "patch_quote_mo", "description": "Modifica MO. Cambiar cant flete: add_flete+flete_qty.", "input_schema": {"type": "object", "properties": {"remove_items": {"type": "array", "items": {"type": "string"}}, "add_colocacion": {"type": "boolean"}, "add_flete": {"type": "string"}, "flete_qty": {"type": "integer"}}, "required": []}},
]


# ── HELPERS ───────────────────────────────────────────────────────────────────

def _extract_column_updates_from_analysis(
    analysis: dict, current_quote,
) -> dict:
    """PR #375 — Arma el dict de update() para columnas dedicadas de Quote
    (client_name, project, material, localidad) desde el análisis del brief,
    respetando lo que ya existe.

    Usado por `_run_dual_read` para que el quote quede visible en el
    listado del dashboard desde el turno 1 (sin esperar a que el while
    loop de Claude corra `_extract_quote_info` — ese punto nunca se
    alcanza si el flujo emite `context_analysis` y hace return early).

    Reglas:
    - Sólo propone columnas que están vacías en el quote actual
      (`""` o `None`). NO pisa valores previos del operador.
    - Sanitiza: strip whitespace, remueve markdown bold (\\*\\*), y
      trunca a 450 chars (DB columns son VARCHAR(500)).
    - Si `analysis` es None/empty o `current_quote` es None, devuelve {}.
    - Si el `analysis` no tiene un campo, ese no se toca.

    Args:
        analysis: dict del brief_analyzer (puede contener client_name,
                  project, material, localidad como strings o None).
        current_quote: ORM Quote object con los valores actuales en DB.
                       Si es None, no se puede comparar → devuelve {}.

    Returns:
        Dict con las columnas a updatear (mapeable directo a values() del
        update). Vacío si no hay nada que actualizar.
    """
    import re as _re
    if not current_quote or not analysis:
        return {}
    _MAX_FIELD = 450

    def _clean(s) -> str:
        if not s or not isinstance(s, str):
            return ""
        s = _re.sub(r"[\r\n]+", " ", s)
        s = _re.sub(r"\*+", "", s)
        return s.strip()[:_MAX_FIELD]

    updates: dict = {}
    # Sólo tocamos columnas vacías. "" y None se consideran vacías.
    def _is_empty(v) -> bool:
        return v is None or v == ""

    candidates = [
        ("client_name", analysis.get("client_name")),
        ("project", analysis.get("project")),
        ("material", analysis.get("material")),
        ("localidad", analysis.get("localidad")),
    ]
    _loc_defecto = (getattr(current_quote, "quote_breakdown", None) or {}) if current_quote else {}
    _loc_defecto = isinstance(_loc_defecto, dict) and _loc_defecto.get("localidad_source") == "defecto"
    for field, raw_value in candidates:
        if field == "localidad" and _loc_defecto:
            pass  # la puso el sistema: la del pedido la reemplaza
        elif not _is_empty(getattr(current_quote, field, None)):
            # Operador o flujo anterior ya seteó valor — no pisar.
            continue
        cleaned = _clean(raw_value)
        if cleaned:
            updates[field] = cleaned
    return updates


def _build_inferred_project_block(quote) -> Optional[dict]:
    """Bloque de system prompt con el project sugerido por el sistema.

    Solo si `quote_breakdown.project_source == "inferred"` y hay project.
    Sin `cache_control` (el prompt ya usa breakpoints; tope de 4).
    """
    if quote is None:
        return None
    bd = getattr(quote, "quote_breakdown", None)
    if not isinstance(bd, dict) or bd.get("project_source") != "inferred":
        return None
    pj = getattr(quote, "project", None)
    if not isinstance(pj, str) or not pj.strip():
        return None
    return {
        "type": "text",
        "text": (
            f"PROYECTO/OBRA YA DEFINIDO: «{pj.strip()}» (sugerido por el sistema "
            "desde cliente/material/tipo de trabajo). Usalo tal cual como "
            "`project` en calculate_quote y generate_documents. NO lo pidas. "
            "Si el operador indica otro nombre de obra, actualizalo con update_quote."
        ),
    }


def _extract_quote_info(user_message: str) -> dict:
    """Extrae cliente, obra y material del mensaje, respetando los chips de «Nuevo presupuesto».

    La pantalla de entrada antepone una primera línea «Cliente: X · Ambiente: Y · Plazo: Z». Esa línea
    se lee aparte: antes el extractor la trataba como parte del brief y el cliente quedaba como
    «X · Ambiente:». El ambiente del chip es la obra salvo que el texto traiga «Obra:» / «Proyecto:».
    """
    import re as _re
    # El navegador manda los saltos de línea del textarea como \r\n: sin normalizarlos, la línea en
    # blanco que separa los chips del brief no se reconoce y «Ambiente»/«Plazo» se pegan al cliente.
    msg = (user_message or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    chips: dict = {}
    # Un chip puede venir vacío («Cliente: · Ambiente: cocina · Plazo:»): el operador no lo completó. Sigue siendo
    # la línea de chips; el dato vacío queda sin cargar (el Paso 2 lo pide), no se confunde con el siguiente rótulo.
    # La pantalla separa los chips del brief con una línea en blanco. Sin ella (formato clásico
    # «Cliente: X, Obra: Y» en una línea) no son chips. Y un valor con otro rótulo adentro tampoco.
    first, sep, rest = msg.partition("\n\n")
    if "\n" in first and " · " in first.split("\n", 1)[0]:
        # El separador de secciones (varios materiales) deja los chips pegados al texto, sin línea en blanco.
        first, _, resto_linea = first.partition("\n")
        sep, rest = "\n\n", (resto_linea + ("\n\n" + rest if rest else "")).strip()
    segs = [x.strip() for x in first.split(" · ")]
    if (
        sep
        and "\n" not in first
        and all(_re.match(r"(?i)^(cliente|ambiente|plazo):(\s*\S.*)?$", x) for x in segs)
        and not _re.search(r"(?i)\b(obra|proyecto|material|tel|tel[eé]fono|e-?mail)\s*:", first.split(":", 1)[1])
    ):
        for x in segs:
            k, _, v = x.partition(":")
            chips[k.strip().lower()] = v.strip()
        msg = rest.strip()
    info = _extract_quote_info_raw(msg)
    if chips.get("cliente"):
        info["client_name"] = chips["cliente"]
    if chips.get("ambiente"):
        # «la obra es en Rosario…» no es un título: solo un rótulo explícito «Obra:» / «Proyecto:» le gana al chip.
        explicito = _re.search(r"(?i)\b(obra|proyecto)\s*:", msg)
        if not info.get("project") or not explicito:
            info["project"] = chips["ambiente"]
    if chips.get("plazo"):
        info["plazo"] = chips["plazo"]
    elif not info.get("plazo"):
        # «Plazo: 3 semanas» escrito como renglón del brief (sin chips): también es del operador.
        m_pz = _re.search(r"(?im)^\s*plazo\s*:[ \t]*(\S[^\n]*)$", msg)
        if m_pz:
            info["plazo"] = m_pz.group(1).strip()
    return info


def _extract_quote_info_raw(user_message: str) -> dict:
    """Extract client name, project (obra) and material from user message.

    Reconoce múltiples formatos típicos del operador:
      - "Cliente: X, Obra: Y"         (keywords explícitas)
      - "Munge, Obra: A1335"          (nombre + "obra:")
      - "Munge / A1335"               (separador simple cliente/obra)
      - "Pérez — obra Casa Laprida"   (dash)
      - "cliente X proyecto Y material Z"
      - "**CLIENTE:** X **OBRA:** Y"   (brief con Markdown bold)
    """
    import re
    info = {}
    msg = (user_message or "").strip()
    if not msg:
        return info
    # Strip Markdown bold/italic antes de regex-extraer. El operador a veces
    # pega un brief formateado ("**CLIENTE:** Luciana") y los asteriscos se
    # colaban dentro de los valores capturados ("** Luciana" en vez de
    # "Luciana"), además de romper el slicing del extractor de material.
    msg = re.sub(r"\*{1,3}", "", msg)

    # Delimitadores que señalan fin del nombre. "obra" y "proyecto" son
    # límite válido para cortar el nombre del cliente cuando vienen juntos.
    #
    # PR #410 — agregar `[:\s]` (acepta `OBRA:` o `OBRA `) en lugar de
    # solo `\s` (que requería espacio). Caso DYSCON: brief en una sola
    # línea `CLIENTE: DYSCON S.A. OBRA: Unidad...` no cortaba en `OBRA:`
    # porque después de OBRA hay `:` (no whitespace) → cliente absorbía
    # todo. Mismo bug aplica a `MATERIAL:`, `PROYECTO:`, etc.
    #
    # PR #511 — anclas de contacto (tel/cel/email/...). Mismo bug class que
    # el lookahead de brief_analyzer y products_only_detector: sin estos
    # delimiters, `Cliente: Juan Pérez Tel: 3415... Email: juan@x.com` en una
    # sola línea hacía que `client_name` absorbiera el teléfono y el mail.
    # Cortamos antes del label de contacto (acepta `Tel:` o `Tel `).
    _DELIMITERS = (
        r"\s*,|\s+con\s|\s+en\s|\s+lleva|\s+sin\s"
        r"|\s+proyecto[:\s]|\s+obra[:\s]|\s+presupuesto[:\s]|\s+mesada\s|\s+cocina\s"
        r"|\s+ba[ñn]o\s|\s+departamento\s|\s+edificio\s|\s+cotizar\s"
        r"|\s+medidas\s|\s+colocacion\s|\s+colocación\s|\s+z[oó]calo\s"
        r"|\s+anafe\s|\s+bacha\s|\s+pileta\s|\s+flete\s|\s+demora\s"
        r"|\s+plazo\s|\s+material[:\s]|\s+isla\s|\s+lavadero\s|\s+vanitory\s"
        r"|\s+revestimiento\s|\s+frentin\s|\s+frent[ií]n\s|\s+regrueso\s"
        r"|\s+pulido\s|\s+descuento\s|\s+consultar\s"
        r"|\s+tel[:\s]|\s+tel[eé]fono[:\s]|\s+cel[:\s]|\s+celular[:\s]"
        r"|\s+whats?app[:\s]|\s+m[oó]vil[:\s]"
        r"|\s+e-?mail[:\s]|\s+mail[:\s]|\s+correo[:\s]"
    )

    # PR #410 helper — preservar capitalización del input cuando viene
    # 100% en mayúsculas (caso "DYSCON S.A."). `.title()` lo cambiaba
    # a "Dyscon S.A.", borrando convención del operador. Si el match
    # tiene letras y todas son mayúsculas, devolver tal cual; si no,
    # aplicar title como antes.
    def _preserve_case(text: str) -> str:
        stripped = text.strip()
        # Solo letras alfabéticas (excluye dígitos, espacios, puntos, &).
        letters = [c for c in stripped if c.isalpha()]
        if letters and all(c.isupper() for c in letters):
            return stripped
        return stripped.title()

    # 1) "Cliente: X" / "Clienta: X" explícito
    match = re.search(
        rf"(?:cliente|clienta)[:\s]+(.+?)(?:{_DELIMITERS}|\n|$)",
        msg, re.IGNORECASE,
    )
    if match:
        # «el cliente de la tarde (no le pedí el nombre)» habla del cliente, no lo nombra: sin dos puntos, una
        # preposición o la palabra «nombre» después de «cliente» no es un nombre.
        crudo = match.group(1).strip()
        con_dos_puntos = ":" in msg[match.start():match.start(1)]
        no_es_nombre = "nombre" in crudo.lower() or (
            not con_dos_puntos and re.match(r"(?i)(de|del|que|q|para|nuevo|nueva|y|o)\b", crudo)
        )
        if not no_es_nombre:
            info["client_name"] = _preserve_case(crudo)

    # 2) "Proyecto: Y" / "Obra: Y" (ambos aceptados).
    # PR #410 — cortar también por `material:` (mismo bug de header
    # en una sola línea: `OBRA: ... MATERIAL: ...` no cortaba antes).
    # «Obra en Funes (casa nueva)…» es prosa, no un título de obra: sin dos puntos, «obra» /
    # «proyecto» seguidos de una preposición no abren un nombre de obra.
    proj_match = re.search(
        r"(?:proyecto|obra)(?::\s*|\s+(?!(?:en|de|del|nueva|nuevo|para|a|con|particular)\b))(.+?)(?:\s+material[:\s]|\n|,|$)",
        msg, re.IGNORECASE,
    )
    if proj_match:
        info["project"] = _preserve_case(proj_match.group(1))

    # 3) Fallback cliente: si no hay keyword "cliente" pero hay estructura
    #    "X, Obra: Y" o "X — Obra Y" → X es el cliente.
    if not info.get("client_name"):
        m = re.match(
            r"\s*([A-Za-zÁÉÍÓÚÑáéíóúñ][A-Za-zÁÉÍÓÚÑáéíóúñ0-9\s\.'&]{1,80}?)\s*[,—\-]\s*(?:obra|proyecto)\b",
            msg, re.IGNORECASE,
        )
        if m:
            info["client_name"] = _preserve_case(m.group(1))

    # 4) Fallback adicional: "Nombre / Obra" — separador /
    if not info.get("client_name") and not info.get("project"):
        m2 = re.match(
            r"\s*([A-Za-zÁÉÍÓÚÑáéíóúñ][A-Za-zÁÉÍÓÚÑáéíóúñ\s\.'&]{1,80}?)\s*/\s*(.+?)$",
            msg,
        )
        if m2:
            info["client_name"] = _preserve_case(m2.group(1))
            info["project"] = _preserve_case(m2.group(2))

    # Try to find material name — opera sobre `msg` (ya sin Markdown bold)
    # para que briefs formateados con "**MATERIAL:** Purastone..." extraigan
    # "Purastone Blanco Nube" limpio en vez de "TERIAL:** Purastone...".
    material_keywords = [
        "silestone", "dekton", "neolith", "purastone", "puraprima",
        "laminatto", "negro brasil", "blanco norte", "granito",
        "mármol", "marmol",
    ]
    msg_lower = msg.lower()
    for kw in material_keywords:
        if kw in msg_lower:
            # Find the full material name around the keyword
            idx = msg_lower.index(kw)
            # Grab surrounding words for context. Hard-cap both sides to
            # prevent runaway extraction when message has no comma/space.
            start = max(0, msg.rfind(" ", 0, idx) + 1)
            # Limit start to at most 10 chars before idx (avoid capturing
            # markdown headers like "**MATERIAL:**" or prior lines).
            start = max(start, idx - 10, msg.rfind("\n", 0, idx) + 1)  # nunca cruza al renglón anterior
            # End: prefer newline/comma/" con ", fallback to +40 chars
            candidates = []
            for delim in ["\n", "\r", ",", " con ", " — ", " - "]:
                p = msg.find(delim, idx)
                if p != -1:
                    candidates.append(p)
            end = min(candidates) if candidates else min(len(msg), idx + 40)
            # Hard cap: material name never > 100 chars
            end = min(end, idx + 100)
            # El material es un nombre corto: se corta en el primer fin de
            # frase. Sin esto la coma decimal de "2,40" partía la frase y
            # quedaba "Silestone Blanco Norte 20mm. Mesada en L: tramo 1 de 2".
            from app.modules.quote_engine.brief_analyzer import _clean_material
            _mat_raw = msg[start:end].strip()
            # «silestone blanco norte de 2 x 0,60»: las medidas no son parte del nombre del material.
            _mat_raw = re.sub(r"(?i)\s+(?:de\s+)?\d[\d.,]*\s*(?:x|×|por)\b.*$", "", _mat_raw).strip()
            _mat_raw = re.sub(r"(?i)\s+de\s+\d*$", "", _mat_raw).strip() or _mat_raw
            # «silestone blanco zeus mesada 2»: lo que sigue ya es la descripción de una pieza, no el material.
            _mat_raw = re.sub(
                r"(?i)\s+(?:mesadas?|isla|alzada|pileta|bacha|anafe|z[oó]calos?|frent[ií]n|regrueso|tramo|pata|patas|"
                r"tomas?|ba[ñn]os?|cocina|lavadero|quincho|vanitory)\b.*$", "", _mat_raw,
            ).strip() or _mat_raw
            # «granito negro boreal y» (la pieza que sigue ya se cortó): los conectores finales no son del nombre.
            from app.modules.quote_engine.brief_splitter import quitar_conectores_finales
            _mat_raw = quitar_conectores_finales(_mat_raw) or _mat_raw
            info["material"] = _clean_material(_mat_raw) or _mat_raw
            break

    return info


# ─────────────────────────────────────────────────────────────────────
# PR #416 — Intent classifier para guardrail post-Paso 2.
#
# Objetivo: bloquear `generate_documents` cuando el último mensaje del
# operador NO es una confirmación explícita. Caso real (DYSCON post-#415):
#
#   1. Paso 2 renderizado correcto.
#   2. Operador: "flete + toma medidas Piñero $100.000 poner 3 fletes"
#      → Sonnet recalcula OK (mensaje largo + numérico).
#   3. Operador: "Armado frentín en mano de obra no va."
#      → Sonnet va directo a generate_documents (mensaje corto + heurística
#         `len < 200` lo marca como confirm) → PDF con datos viejos.
#
# Filosofía (review feedback):
#   - Confirmación = whitelist POSITIVA. Sin señal explícita, no es
#     confirmación — independiente del length. "Length < 200" es proxy
#     basura ya quemado dos veces.
#   - Modificación = (imperativo + noun) OR (negación + concepto).
#     Dos detectores semánticos distintos, no uno solo con AND.
#   - Bloquear generate_documents = ausencia de confirm Y presencia de
#     mod (o ambiguo). Esto reduce blast radius — no bloquea por
#     keyword de negación suelta ("no va a haber problema, generá").
#
# Deuda anotada: si aparece un 4° caso whack-a-mole (ya van pileta /
# regrueso+material / confirm-mod), refactor a clasificador Haiku con
# 1 call: "CONFIRM | MODIFY | OTHER". Por ahora keywords basta.
# ─────────────────────────────────────────────────────────────────────

# Whitelist: si el mensaje contiene EXACTAMENTE alguna de estas frases
# (o sustring claro), es confirmación. La regla es positiva-explícita.
_CONFIRM_PHRASES = (
    "confirmo",
    "confirmar",
    "confirmá",
    "dale",
    # "generá"/"genera"/"generar" como invocación directa post-Paso 2.
    # Padded con espacios para evitar match en "regenerá" / "considera".
    " genera ",
    " generá ",
    " generar ",
    "imprimí",
    "imprimir",
    "listo",
    "perfecto",
    "todo ok",
    "todo bien",
    "está bien",
    "esta bien",
    "está perfecto",
    "esta perfecto",
    "aprobado",
    "apruebo",
    " sí ",      # con espacios para evitar matches en "siglo", "asíduo", etc.
    " si ",
    "yes",
    "ok ",       # "ok" suelto; el espacio post evita "okay" parcial
)

# Imperativos que indican modificación cuando van con un sustantivo.
_MOD_IMPERATIVES = (
    "agreg", "sumá", "sumar", "añad", "poné", "poner",
    "sac", "quit", "remov", "borr", "elimin",
    "cambi", "modific", "correg", "edit", "ajust", "rectific",
    "actualiz", "reemplaz",
)

# Sustantivos / conceptos que pueden ser objeto de modificación.
# Cubre material (zócalo/mesada/tramo/sector — del card-editor) y
# MO/comercial (frentín, regrueso, flete, anafe, colocación, descuento,
# pileta, bacha). Lista deliberadamente amplia para detectar mod intent
# — el AND con imperativo o la negación-cerca evita falsos positivos.
_MOD_NOUNS = (
    "zócal", "zocal", "mesada", "tramo", "pieza", "sector",
    "bacha", "pileta", "frentín", "frentin", "regrueso",
    "flete", "anafe", "colocación", "colocacion", "armado",
    "mano de obra", "descuento", "merma", "iva", "material",
    "precio", "total",
)

# Negaciones que indican modificación cuando aparecen cerca de un
# concepto (`_MOD_NOUNS`). Distintas semánticamente de los imperativos
# — ej: "el frentín no va", "el descuento no aplica".
_NEG_PATTERNS = (
    "no va", "no debe", "no incluir", "no aplicar", "no aplica",
    "no corresponde", "no usar", "no quiero",
    "fuera de", "sacar", "quitar",  # imperativos también, pero también pueden venir solos
)


def _user_intent(msg: str) -> str:
    """Clasifica el intent del último mensaje del operador.

    Returns:
        "confirm"  — operador confirmó explícitamente (whitelist positiva).
        "modify"   — operador pidió un cambio (imperativo+noun o
                     negación+concepto).
        "other"    — ambiguo / otro / vacío. **Default conservador**:
                     trata como NO-confirmación.

    El guardrail de `generate_documents` solo permite ejecutar si
    intent=="confirm". "modify" y "other" lo bloquean — la diferencia
    es solo el mensaje de error que ve el LLM (mod = "recalculá",
    other = "pedí confirmación explícita").
    """
    if not msg or not msg.strip():
        return "other"
    m = msg.lower().strip()

    # 1. Confirmación: whitelist explícita.
    # Padding con espacios para que substrings precisos matcheen
    # (ej: " sí " no matchea "siglo" pero sí "tengo sí en el medio").
    _padded = f" {m} "
    is_confirm = any(phrase in _padded for phrase in _CONFIRM_PHRASES)

    # 2. Modificación — DOS detectores OR'ed.
    # 2a. Imperativo + sustantivo en el mismo mensaje.
    has_imp = any(kw in m for kw in _MOD_IMPERATIVES)
    has_noun = any(kw in m for kw in _MOD_NOUNS)
    is_modify = has_imp and has_noun
    # 2b. Negación + sustantivo (sin requerir imperativo).
    # Ej: "el frentín no va", "el descuento no aplica".
    if not is_modify and has_noun:
        is_modify = any(neg in m for neg in _NEG_PATTERNS)

    # Un pedido de cambio gana sobre la confirmación: "dale, pero sacá el
    # flete" NO es una confirmación (saldría el PDF sin el cambio pedido).
    if is_modify:
        return "modify"
    if is_confirm:
        return "confirm"
    return "other"


# PR #413 — Brief guards: extract structured data from operator brief
# to override LLM (Sonnet) hallucinations or omissions in calc_input.
# Used in the `mo-list-authority` block to compare brief vs Sonnet
# inputs and force corrections.
#
# Filosofía: Sonnet alucina números o droppea info del brief. El guard
# backend extrae literal del brief y compara. Si difieren con el input
# del LLM, override + log ruidoso para telemetría.

def _extract_regrueso_ml_from_brief(brief: str) -> tuple[float | None, str]:
    """Extrae los ml de regrueso del brief del operador.

    Estrategia estricta — devuelve `(ml, reason)`:
      - `("ok", float)` — exactamente 1 mención cuantificada de regrueso
        + valor numérico de ml ≤ 80 chars de distancia.
      - `(None, "not_found")` — no hay mención de regrueso.
      - `(None, "aborted_a_definir")` — regrueso mencionado pero con
        "a definir" / "aprox" / "?" cerca → no auto-inyectar (pedido
        del operador: que falle ruidoso, no dato silencioso mal).
      - `(None, "multiple_matches")` — más de 1 par regrueso+ml en el
        brief (ej: "regrueso shower 8ml + regrueso mesada 60ml") →
        operador debe consolidar o pasarlo explícito.
      - `(None, "qualitative_only")` — regrueso mencionado sin un
        número de ml asociado (ej: "lleva regrueso 5cm" sin total).

    Reusada por el guard de `mo-list-authority` antes de
    `calculate_quote` para detectar:
      - Sonnet omitió regrueso: brief tiene → input no.
      - Sonnet alucinó regrueso_ml: brief tiene N → input tiene M.

    Si esta función devuelve None+motivo, el guard NO inyecta y deja
    que el operador resuelva — mejor falla ruidoso que cobrar mal.
    """
    import re
    if not brief:
        return None, "not_found"

    text = brief.lower()
    # Match each mention of "regrueso" word.
    matches = list(re.finditer(r"\bregrueso\b", text))
    if not matches:
        return None, "not_found"

    # For each mention, look up to 80 chars to the right for `\d ml`
    # and check for "a definir" / "aprox" qualifier.
    _aborts = ("a definir", "aprox", "aproximadamente", "consultar", "a confirmar")
    found_values: list[float] = []
    has_aborted = False
    for m in matches:
        end = min(len(text), m.end() + 80)
        window = text[m.start():end]
        # Abort markers cerca → ignorar este match (operador todavía
        # no decidió). Otros matches pueden seguir contando.
        if any(a in window for a in _aborts):
            has_aborted = True
            continue
        # Buscar primer número con `ml` en la ventana.
        ml_match = re.search(r"(\d+(?:[.,]\d+)?)\s*ml\b", window)
        if ml_match:
            raw = ml_match.group(1).replace(",", ".")
            try:
                found_values.append(float(raw))
            except ValueError:
                pass

    if has_aborted and not found_values:
        return None, "aborted_a_definir"
    if len(found_values) == 0:
        return None, "qualitative_only"
    if len(found_values) > 1:
        # Más de un valor cuantificado → no inyectar, falla ruidoso.
        return None, "multiple_matches"
    return found_values[0], "ok"


def _brief_mentions_gris_mara_variant(brief: str) -> str | None:
    """Devuelve la variante de Gris Mara que el operador pidió en el
    brief, o None si no especificó variante.

    Variantes reconocidas: "fiamatado" o "leather".

    Estrategia: requiere que la variante aparezca ≤ 80 chars de la
    palabra "gris mara" para no confundirse con menciones casuales
    en otra parte del brief (ej: "antes pedimos fiamatado pero ahora
    Gris Mara estándar" → no debe matchear fiamatado).
    """
    if not brief:
        return None
    text = brief.lower()
    if "gris mara" not in text:
        return None
    import re
    # Para cada mención de "gris mara", chequear ±80 chars por
    # "fiamatado"/"leather". Asimétrico hacia adelante (es lo más
    # común) pero tolera atrás también.
    for m in re.finditer(r"gris\s+mara", text):
        start = max(0, m.start() - 80)
        end = min(len(text), m.end() + 80)
        window = text[start:end]
        if "fiamatado" in window:
            return "fiamatado"
        if "leather" in window:
            return "leather"
    return None


def _serialize_content(content) -> list:
    """Convert Anthropic SDK content blocks to JSON-serializable dicts."""
    result = []
    for block in content:
        if hasattr(block, "model_dump"):
            d = block.model_dump()
            # Los modelos 5.x devuelven bloques de pensamiento con campos de más: la API los rechaza al reenviarlos.
            if d.get("type") == "thinking":
                if not d.get("thinking"):
                    continue  # pensamiento omitido (vacío): la API no lo acepta de vuelta
                d = {k: d[k] for k in ("type", "thinking", "signature") if k in d}
            elif d.get("type") == "redacted_thinking":
                d = {k: d[k] for k in ("type", "data") if k in d}
            result.append(d)
        elif isinstance(block, dict):
            result.append(block)
        else:
            result.append({"type": "text", "text": str(block)})
    return result


# ── TOOL RESULT COMPACTION ────────────────────────────────────────────────────
# After the agent processes a tool result, we don't need the full JSON in
# subsequent iterations. Compact it to save ~3,000-5,000 tokens per quote.

_COMPACT_KEYS = {
    "calculate_quote": ["ok", "material_name", "material_m2", "material_total", "material_currency",
                        "total_ars", "total_usd", "discount_pct", "merma"],
    "catalog_batch_lookup": None,  # Already compact, keep as-is
    "generate_documents": ["ok", "generated", "results"],
}


def _compact_tool_results(assistant_messages: list) -> list:
    """Compact old tool results in assistant_messages to reduce context size.
    Only compacts messages before the last assistant+user pair (keeps the most recent full)."""
    if len(assistant_messages) < 4:
        return assistant_messages  # Not enough history to compact

    compacted = []
    # Keep last 2 messages (latest assistant response + tool results) intact
    to_compact = assistant_messages[:-2]
    to_keep = assistant_messages[-2:]

    for msg in to_compact:
        if msg.get("role") == "user" and isinstance(msg.get("content"), list):
            new_content = []
            for block in msg["content"]:
                if block.get("type") == "tool_result":
                    try:
                        result = json.loads(block["content"])
                        # Compact known large results
                        compacted_result = _compact_single_result(result)
                        new_content.append({
                            **block,
                            "content": json.dumps(compacted_result),
                        })
                    except (json.JSONDecodeError, TypeError):
                        new_content.append(block)
                else:
                    new_content.append(block)
            compacted.append({**msg, "content": new_content})
        else:
            compacted.append(msg)

    return compacted + to_keep


def _compact_single_result(result: dict) -> dict:
    """Reduce a tool result to essential fields."""
    if not isinstance(result, dict):
        return result

    # For calculate_quote results (largest: ~2000 tokens)
    if result.get("ok") and result.get("piece_details"):
        return {
            "ok": True,
            "_compacted": True,
            "material_name": result.get("material_name"),
            "material_m2": result.get("material_m2"),
            "material_total": result.get("material_total"),
            "material_currency": result.get("material_currency"),
            "total_ars": result.get("total_ars"),
            "total_usd": result.get("total_usd"),
            "discount_pct": result.get("discount_pct"),
            "mo_count": len(result.get("mo_items", [])),
            "sinks_count": len(result.get("sinks", [])),
        }

    # For batch lookup results (moderate)
    if result.get("results") and result.get("count"):
        compact = {"count": result["count"], "results": {}}
        for k, v in result["results"].items():
            if isinstance(v, dict) and v.get("found"):
                compact["results"][k] = {
                    "found": True,
                    "sku": v.get("sku"),
                    "name": v.get("name", "")[:30],
                    "price": v.get("price_usd") or v.get("price_ars"),
                    "currency": v.get("currency"),
                }
            else:
                compact["results"][k] = v
        return compact

    return result


# ── RETRY CONFIG ─────────────────────────────────────────────────────────────

MAX_RETRIES = 5
RETRY_DELAYS = [5, 10, 15, 20, 30]
MAX_ITERATIONS = 15  # Safety limit — prevent infinite tool loops


# PR #402 — sentinel exception para escape limpio del bloque de merges
# en el handler de [CONTEXT_CONFIRMED] cuando el dual_read viene de
# texto (`source="TEXT"`). Evita corromper el despiece textual con
# merges de patas de isla / alzada que no aplican.
class _PR402SkipMerges(Exception):
    """Sentinel — no es un error, control de flow."""
    pass


# ── AGENT SERVICE ─────────────────────────────────────────────────────────────

from app.modules.agent.question_guard import MUTATING_TOOLS, is_pure_question, with_question_addendum


class AgentService:
    def __init__(self):
        self.client = anthropic.AsyncAnthropic(
            api_key=settings.ANTHROPIC_API_KEY,
            max_retries=0,  # Disable SDK internal retry — we handle it ourselves
            default_headers={"anthropic-beta": "prompt-caching-2024-07-31"},
        )

    async def stream_chat(
        self,
        quote_id: str,
        messages: list,
        user_message: str,
        plan_bytes: Optional[bytes],
        plan_filename: Optional[str],
        extra_files: Optional[list] = None,
        db: AsyncSession = None,
        request=None,  # FastAPI Request — opcional, usado por audit log_event.
        scope: str = "flujo",
    ) -> AsyncGenerator[dict, None]:
        # PR #385 — traza de entrada al loop agéntico. Sabemos qué llega
        # del frontend (mensaje, adjuntos) y qué estado del breakdown
        # tenemos al arrancar (gates de flow). Todo lo que pase después
        # se encadena a este entry point.
        from app.modules.agent._trace import (
            log_stream_enter,
            log_bd_mutation,
            log_sse_structural,
            log_tool_call,
            log_tool_result,
            log_apply_answers,
            log_build_commercial_attrs,
            log_build_derived_isla_pieces,
            log_build_verified_context,
            log_messages_persist,
        )
        try:
            _q_enter = await db.execute(select(Quote).where(Quote.id == quote_id))
            _bd_enter = (_q_enter.scalar_one_or_none() or Quote()).quote_breakdown or {}
        except Exception:
            _bd_enter = {}
        quote_id_actual.set(quote_id)  # las lecturas de plano y demás registran su costo contra este presupuesto
        log_stream_enter(
            quote_id=quote_id,
            user_message=user_message,
            plan_bytes=plan_bytes,
            extra_files=extra_files,
            bd_pre=_bd_enter,
        )
        # Audit: agent.stream_started — entrada del loop agéntico.
        await _audit(
            db, event_type="agent.stream_started", source="agent",
            summary=f"Agent stream started ({len(messages)} prior msgs, {len(user_message or '')} chars)",
            request=request, quote_id=quote_id,
            turn_index=len(messages),
            payload={"prior_msgs": len(messages), "msg_chars": len(user_message or ""),
                     "has_plan": bool(plan_bytes), "extra_files": len(extra_files or [])},
        )

        # ── Chat enfocado en una pieza: responde solo sobre esa pieza, SIN herramientas y sin
        # tocar el historial ni el flujo del presupuesto.
        from app.modules.agent.piece_qa import SYSTEM as _PQ_SYSTEM, build_piece_context, parse_piece_chat
        _pq = parse_piece_chat(user_message)
        if _pq is not None:
            _pq_id, _pq_question = _pq
            try:
                from app.modules.agent.router import _serialize_dual_read_to_pieces
                _pq_quote = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
                _pq_bd = (_pq_quote.quote_breakdown or {}) if _pq_quote else {}
                _pq_pieces = _serialize_dual_read_to_pieces(_pq_bd.get("dual_read_result"))
                _pq_piece = next((p for p in _pq_pieces if str(p.get("id")) == _pq_id), None)
                _pq_brief = _pq_bd.get("brief_original")
                if not _pq_brief and _pq_quote and _pq_quote.messages:
                    for _m in _pq_quote.messages:
                        if _m.get("role") == "user":
                            _c = _m.get("content")
                            _pq_brief = _c if isinstance(_c, str) else " ".join(
                                b.get("text", "") for b in (_c or []) if isinstance(b, dict) and b.get("type") == "text"
                            )
                            break
                _pq_ctx = build_piece_context(
                    _pq_piece,
                    {"material": getattr(_pq_quote, "material", None), "localidad": getattr(_pq_quote, "localidad", None)},
                    _pq_brief,
                )
                _pq_resp = await self.client.messages.create(
                    **params_de_llamada(settings.ANTHROPIC_MODEL, 600, temperatura_cero=False),
                    system=_PQ_SYSTEM,
                    messages=[{"role": "user", "content": f"{_pq_ctx}\n\nPREGUNTA DEL OPERADOR: {_pq_question}"}],
                )
                await registrar_uso(quote_id, settings.ANTHROPIC_MODEL, getattr(_pq_resp, "usage", None), "agente_aux")
                _pq_text = texto_de(_pq_resp).strip()
                yield {"type": "text", "content": _pq_text or "No pude armar la respuesta. Probá de nuevo."}
            except Exception as _e_pq:  # noqa: BLE001
                logging.warning(f"[piece-chat] {quote_id}/{_pq_id}: {_e_pq}")
                yield {"type": "text", "content": "No pude responder sobre esta pieza ahora. Probá de nuevo en un momento."}
            yield {"type": "done", "content": ""}
            return

        # ── Chat de ayuda de un paso (Contexto, Despiece, Cálculo, PDF): explica, no ejecuta.
        # SIN herramientas, sin plano y sin tocar `quote.messages` ni el breakdown.
        from app.modules.agent import help_chat as _hc
        if _hc.es_scope_ayuda(scope) and not plan_bytes and not extra_files:
            _hc_scope = scope.strip().lower()
            _hc_kind = _hc.clasificar(user_message)
            if _hc_kind == "avanzar":
                yield {"type": "text", "content": _hc.texto_avanzar(_hc_scope)}
            elif _hc_kind == "cambio":
                yield {"type": "text", "content": _hc.texto_cambio(_hc_scope)}
            else:
                try:
                    _hc_quote = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
                    _hc_bd = (_hc_quote.quote_breakdown or {}) if _hc_quote else {}
                    from app.modules.quote_engine.caso_ia import extraer_brief
                    _hc_brief = extraer_brief(_hc_quote) if _hc_quote else None
                    if _hc_brief and _hc_brief.startswith("["):  # disparadores internos, no es el pedido
                        _hc_brief = _hc_bd.get("brief_original")
                    _hc_ctx = _hc.build_help_context(_hc_scope, _hc_quote, _hc_brief)
                    _hc_resp = await self.client.messages.create(
                        **params_de_llamada(settings.ANTHROPIC_MODEL, 500, temperatura_cero=False),
                        system=_hc.SYSTEM,
                        messages=[{"role": "user", "content": f"{_hc_ctx}\n\nPREGUNTA DEL OPERADOR: {user_message}"}],
                    )
                    await registrar_uso(quote_id, settings.ANTHROPIC_MODEL, getattr(_hc_resp, "usage", None), "agente_aux")
                    _hc_text = "".join(b.text for b in _hc_resp.content if getattr(b, "type", "") == "text").strip()
                    yield {"type": "text", "content": _hc_text or "No pude armar la respuesta. Probá de nuevo."}
                except Exception as _e_hc:  # noqa: BLE001
                    logging.warning(f"[help-chat] {quote_id}/{_hc_scope}: {_e_hc}")
                    yield {"type": "error", "content": "No pude responder ahora. Probá de nuevo en un momento."}
                    yield {"type": "done", "content": "", "error": True}
                    return
            yield {"type": "done", "content": ""}
            return

        # ── PR #395 — Handle [SYSTEM_TRIGGER:process_saved_plan]
        # EARLY: reemplazamos el mensaje por un brief sintético armado
        # desde las columnas del Quote (client_name, material, localidad,
        # pileta, anafe, notes, etc.) ANTES de que el flow normal lo
        # procese. Efecto: el agente ve ese "brief" como si el operador
        # lo hubiera escrito + el plan_bytes ya fue restaurado desde
        # `source_files` por el endpoint `/chat` → multi_crop + context
        # analyzer corren normal → card de contexto sale llena.
        #
        # Sin este handler, el operador tendría que retipear los datos
        # que el chatbot web ya dejó en columnas para que el brief
        # analyzer los capture. Acá los sintetizamos.
        if user_message.startswith("[SYSTEM_TRIGGER:process_saved_plan]"):
            try:
                _q_ps_res = await db.execute(select(Quote).where(Quote.id == quote_id))
                _q_ps = _q_ps_res.scalar_one_or_none()
                if _q_ps is not None:
                    from app.modules.agent.synthetic_brief import (
                        build_brief_from_quote_columns,
                    )
                    user_message = build_brief_from_quote_columns(_q_ps)
                    logging.info(
                        f"[trace:process-saved-plan:{quote_id}] trigger replaced "
                        f"with synthetic brief ({len(user_message)} chars)"
                    )
            except Exception as _e_ps:
                logging.warning(
                    f"[process-saved-plan:{quote_id}] synthetic brief build failed: "
                    f"{_e_ps}. Falling back to raw trigger → flow puede no activarse."
                )

        # ── Handle CONTEXT_CONFIRMED EARLY (PR G): el operador confirmó la card
        # de análisis de contexto (datos + asunciones + preguntas). Aplicamos
        # las respuestas al dual_read_result guardado, emitimos el chunk de
        # despiece real, y terminamos turno. El próximo [DUAL_READ_CONFIRMED]
        # cerrará el flow.
        if user_message.startswith("[CONTEXT_CONFIRMED]"):
            try:
                _ctx_payload = json.loads(user_message[len("[CONTEXT_CONFIRMED]"):])
                _answers = _ctx_payload.get("answers") or []
                # PR #385 — payload recibido del frontend. `answers` es la
                # lista real que el operador respondió en la card de contexto.
                logging.info(
                    f"[trace:context-confirmed:{quote_id}] payload answers={len(_answers)}"
                )
                for _a in _answers:
                    logging.info(
                        f"[trace:context-confirmed:{quote_id}]   "
                        f"id={_a.get('id')} value={_a.get('value')} label={_a.get('label')}"
                    )
                _qr = await db.execute(select(Quote).where(Quote.id == quote_id))
                _q_ctx = _qr.scalar_one_or_none()
                # Segunda defensa del Paso 2: sin todos los datos de contexto no se pasa al despiece.
                # Interruptor `contexto.bloqueo_activo` (apagado hasta que el formulario avise los
                # faltantes): apagado solo registra, para medir cuántos presupuestos quedarían frenados.
                if _q_ctx is not None:
                    from app.modules.quote_engine.context_requirements import contexto_desde_quote, faltantes as _ctx_faltantes
                    _ctx_falta = _ctx_faltantes(contexto_desde_quote(_q_ctx))
                    if not _ctx_falta["ok"]:
                        _cods = [f["code"] for f in _ctx_falta["faltantes"]]
                        if _cfg("contexto.bloqueo_activo", False):
                            logging.warning(f"[contexto-bloqueo:{quote_id}] faltan {_cods}")
                            yield {"type": "text", "content": "Faltan datos del contexto: " + "; ".join(f["mensaje"] for f in _ctx_falta["faltantes"])}
                            yield {"type": "done", "content": ""}
                            return
                        logging.warning(f"[contexto-sombra:{quote_id}] faltan {_cods}")
                _bd_ctx_pre = dict((_q_ctx.quote_breakdown or {}) if _q_ctx else {})
                _bd_ctx = dict(_bd_ctx_pre)
                _saved_dual = dict(_bd_ctx.get("dual_read_result") or {})
                _dual_before = json.loads(json.dumps(_saved_dual, default=str))
                # PR #402 — Despiece desde texto: el brief lo cerró el
                # operador, los tramos están explícitos y completos. Las
                # mutaciones que vienen abajo (`apply_answers` para
                # frentin/regrueso/zocalos, merges de patas/alzada)
                # corromperían el despiece — pisarían los sectores
                # textuales con valores derivados o vacíos.
                #
                # Las respuestas top-level del contexto (localidad,
                # material, etc.) se preservan en `verified_context_analysis`
                # más abajo y el agente las consume desde ahí cuando arma
                # `calc_input` para `calculate_quote`. No se pierden.
                #
                # Detección: `parsed_pieces_to_card()` setea `source="TEXT"`
                # al top-level del dual_read (text_parser.py:202). Solo
                # tagueado por esa función — duals interactivos (Dual Read
                # del plano) traen otro source o nada.
                _is_text_dispiece = _saved_dual.get("source") == "TEXT"

                # Aplicar las respuestas al dual_read_result — solo para
                # duals interactivos. TEXT salta este bloque.
                if _answers and _saved_dual and not _is_text_dispiece:
                    from app.modules.quote_engine.pending_questions import apply_answers
                    apply_answers(_saved_dual, _answers)
                    # Limpiar pending_questions ya que están respondidas
                    _saved_dual.pop("pending_questions", None)
                elif _is_text_dispiece:
                    # Limpieza defensiva: si por alguna razón el dual TEXT
                    # tiene pending_questions (no debería), las descartamos.
                    _saved_dual.pop("pending_questions", None)
                log_apply_answers(
                    quote_id,
                    flow="context-confirmed",
                    dual_before=_dual_before,
                    dual_after=_saved_dual,
                    answers=_answers,
                )
                # PR #386 — materializar piezas derivadas (patas de isla) como
                # tramos reales del despiece. Antes las patas vivían solo en
                # `verified_derived_pieces` y en un bloque separado del system
                # prompt → el operador no las veía en la card. Ahora aparecen
                # como tramos del sector isla, editables, con flag `_derived`.
                # Idempotente: reconfirmar contexto reemplaza las viejas.
                #
                # PR #402 — Skip merges para despiece TEXT por la misma razón
                # que `apply_answers`: pisarían los sectores textuales.
                if _is_text_dispiece:
                    logging.info(
                        f"[trace:context-confirmed:{quote_id}] "
                        "skipping derived-merge (source=TEXT)"
                    )
                try:
                    if _is_text_dispiece:
                        raise _PR402SkipMerges()
                    from app.modules.quote_engine.despiece_summary import _materializar_patas
                    from app.modules.quote_engine.dual_reader import merge_alzada_tramos_into_dual_read
                    # Sin respuesta de patas (ni acá ni antes) las del despiece quedan como están.
                    _ctx_derived = _materializar_patas(_saved_dual, _answers)
                    log_build_derived_isla_pieces(
                        quote_id,
                        flow="context-confirmed",
                        pieces=_ctx_derived,
                        warnings=[],
                    )
                    # PR #388 — materializar alzada como tramo por sector
                    # (1 tramo: "Alzada cocina" largo=perímetro × alto).
                    # `apply_alzada_answer` ya escribió los campos top-level
                    # `alzada` / `alzada_alto_m` sobre `_saved_dual`. Este
                    # merge los lleva al despiece visible. Si el operador
                    # respondió "no" → `alzada=False` → el helper solo limpia
                    # alzadas previas (idempotencia al reconfirmar).
                    _alzada_active = bool(_saved_dual.get("alzada"))
                    _alzada_alto = _saved_dual.get("alzada_alto_m")
                    _saved_dual = merge_alzada_tramos_into_dual_read(
                        _saved_dual,
                        alto_m=_alzada_alto,
                        active=_alzada_active,
                    )
                    logging.info(
                        f"[trace:context-confirmed:{quote_id}] alzada "
                        f"active={_alzada_active} alto_m={_alzada_alto}"
                    )
                except _PR402SkipMerges:
                    # Path TEXT — escape limpio, no warn.
                    pass
                except Exception as _e_merge:
                    logging.warning(
                        f"[context-confirmed:{quote_id}] derived-merge failed: {_e_merge}",
                        exc_info=True,
                    )
                # Guardar verified_context_analysis (gate para no re-preguntar)
                _bd_ctx["verified_context_analysis"] = _ctx_payload
                _bd_ctx["dual_read_result"] = _saved_dual
                # PR #383 — NO pop `context_analysis_pending`. Se preserva
                # como snapshot para que el endpoint /reopen-context pueda
                # regenerar la card `__CONTEXT_ANALYSIS__` con los mismos
                # data_known + assumptions + pending_questions que el
                # operador vio al confirmar. El gate "ya se confirmó
                # contexto" usa `verified_context_analysis` (no
                # `context_analysis_pending`), por lo que preservarlo no
                # re-dispara la card a mitad del flujo.
                if _q_ctx:
                    await db.execute(
                        update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd_ctx)
                    )
                    await db.commit()
                log_bd_mutation(quote_id, "context-confirmed", _bd_ctx_pre, _bd_ctx)
                logging.info(
                    f"[context-confirmed] {quote_id} applied {len(_answers)} answers, "
                    "emitting dual_read_result"
                )
                # PR #404 — Re-emitir el chunk `dual_read_result` igual
                # que en el path interactivo. El skip que hizo PR #402
                # rompía el contrato con el frontend: ese chunk no es
                # solo "render la card", es el trigger de la transición
                # al estado "confirmar despiece". Sin re-emit, el
                # operador queda en una UI muerta sin botón "Confirmar
                # despiece" activo (la card original en `messages` es
                # texto histórico, no widget interactivo).
                #
                # Lo que SÍ se mantiene de PR #402 (más arriba en este
                # mismo handler) — eso solucionaba el bug real:
                #   1. `apply_answers` no corre cuando source=TEXT
                #      → los tramos textuales NO se mutan.
                #   2. `merge_derived_pieces_into_dual_read` y
                #      `merge_alzada_tramos_into_dual_read` no corren
                #      → los sectores no se pisan con derivados.
                # El re-emit de acá ahora sale con el `_saved_dual`
                # intacto (mismos sectores que el primer emit del brief),
                # así que ya no hay card fantasma.
                _dr_chunk = json.dumps(_saved_dual, ensure_ascii=False)
                log_sse_structural(quote_id, "dual_read_result", _dr_chunk)
                yield {"type": "dual_read_result", "content": _dr_chunk}
                log_sse_structural(quote_id, "done", "")
                yield {"type": "done", "content": ""}
                # PR #379 — Persistir el flujo real al DB:
                # - user turn: el `[CONTEXT_CONFIRMED]<json>` que mandó el
                #   frontend (el frontend lo detecta y renderiza como
                #   pill "Contexto confirmado ✅").
                # - assistant: `__DUAL_READ__<json>` con la card real.
                # Antes persistíamos un fake user "(contexto confirmado)"
                # + marker `_SHOWN_` sin data — ambos quedaban como texto
                # crudo al reabrir el quote.
                try:
                    _turn = [
                        {
                            "role": "user",
                            "content": [{"type": "text", "text": user_message}],
                        },
                        {
                            "role": "assistant",
                            "content": f"__DUAL_READ__{json.dumps(_saved_dual, ensure_ascii=False)}",
                        },
                    ]
                    if _q_ctx:
                        _merged = list(_q_ctx.messages or []) + _turn
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                messages=_merged
                            )
                        )
                        await db.commit()
                        log_messages_persist(
                            quote_id,
                            flow="context-confirmed",
                            added_turns=_turn,
                            total_count=len(_merged),
                        )
                except Exception:
                    pass
                return
            except Exception as _e_ctx:
                logging.error(f"[context-confirmed] handler failed: {_e_ctx}", exc_info=True)
                yield {"type": "text", "content": "No se pudo procesar la confirmación del contexto. Reintentá."}
                yield {"type": "done", "content": ""}
                return

        # ── Handle DUAL_READ_CONFIRMED EARLY: save verified_context + replace
        # user_message BEFORE content is built. Si hacemos esto más tarde,
        # `content` ya tiene el JSON crudo y Claude lo ve como mensaje.
        # Además evitamos que el check de dual_read (más abajo) intercepte.
        _just_confirmed_dual_read = False
        if user_message.startswith("[DUAL_READ_CONFIRMED]"):
            _just_confirmed_dual_read = True
            try:
                _confirmed_json = json.loads(user_message[len("[DUAL_READ_CONFIRMED]"):])
                # Paso 3 (/despiece): el front manda payload vacío (`{}`) y el
                # despiece vigente (con las ediciones) ya está en
                # `quote_breakdown.dual_read_result`. Lo usamos como confirmado.
                if not _confirmed_json:
                    _qr_saved = await db.execute(select(Quote).where(Quote.id == quote_id))
                    _q_saved = _qr_saved.scalar_one_or_none()
                    _confirmed_json = json.loads(json.dumps(
                        ((_q_saved.quote_breakdown or {}) if _q_saved else {}).get("dual_read_result") or {},
                        default=str,
                    ))
                    if not _confirmed_json:
                        yield {"type": "text", "content": "No hay despiece guardado para confirmar."}
                        yield {"type": "done", "content": ""}
                        return
                # PR #385 — payload crudo que llegó del frontend. Este es el
                # punto que el usuario ve en la card editable cuando aprieta
                # "Confirmar medidas". Si aquí el dual_read no refleja lo
                # editado → bug en el componente. Si aquí está bien pero
                # downstream Claude usa otro valor → bug en system prompt
                # injection o derived pieces.
                from app.modules.agent._trace import snapshot_dual_read as _snap_dr
                logging.info(
                    f"[trace:dual-read-confirmed:{quote_id}] payload received: "
                    f"snap={_snap_dr(_confirmed_json)}"
                )
                logging.info(
                    f"[trace:dual-read-confirmed:{quote_id}] pending_answers="
                    f"{len(_confirmed_json.get('pending_answers') or [])}"
                )
                # Aplicar respuestas de pending_questions (ej: zócalos agregados
                # determinísticamente cuando el operador eligió la opción default).
                # El confirmed_json viene con `pending_answers` si el frontend
                # las incluyó.
                try:
                    from app.modules.quote_engine.pending_questions import apply_answers
                    _answers = _confirmed_json.get("pending_answers") or []
                    if _answers:
                        _dr_before_apply = json.loads(json.dumps(_confirmed_json, default=str))
                        apply_answers(_confirmed_json, _answers)
                        log_apply_answers(
                            quote_id,
                            flow="dual-read-confirmed/pending",
                            dual_before=_dr_before_apply,
                            dual_after=_confirmed_json,
                            answers=_answers,
                        )
                except Exception as _e_ans:
                    logging.warning(f"[pending-questions] apply_answers failed: {_e_ans}")
                from app.modules.quote_engine.dual_reader import (
                    build_verified_context,
                    build_commercial_attrs,
                )
                # PR #374 — Juntar atributos comerciales con precedencia
                # explícita (operator_answer > brief > dual_read > default)
                # para que el verified_context le diga al LLM qué wording
                # usar ("confirmado" solo si source=operator_answer). Antes
                # el LLM re-leía el plano y sobreafirmaba ("2 anafes
                # confirmados" cuando dual_read había detectado 1).
                _qr0 = await db.execute(select(Quote).where(Quote.id == quote_id))
                _q0 = _qr0.scalar_one_or_none()
                _bd0_pre = dict(_q0.quote_breakdown or {}) if _q0 else {}
                _bd0 = dict(_bd0_pre)
                _saved_dual = _bd0.get("dual_read_result") or {}
                # Reconstruir el analysis del brief (si está cacheado).
                # Fallback: diccionario vacío → reconcile se cae al dual_read.
                _ctx_analysis = _bd0.get("brief_analysis") or {}
                # Respuestas del operador a la card de contexto
                # (verified_context_analysis guarda `{"answers": [...]}`).
                _vca = _bd0.get("verified_context_analysis") or {}
                _op_answers_ctx = _vca.get("answers") or []
                # Sumar también las pending_answers aplicadas en este turno
                # (frontend las manda dentro del _confirmed_json).
                _op_answers_turn = _confirmed_json.get("pending_answers") or []
                _op_answers = list(_op_answers_ctx) + list(_op_answers_turn)
                # PR #385 — explicitar qué answers entran a los builders.
                logging.info(
                    f"[trace:dual-read-confirmed:{quote_id}] operator_answers "
                    f"ctx={len(_op_answers_ctx)} turn={len(_op_answers_turn)} total={len(_op_answers)}"
                )
                for _oa in _op_answers:
                    logging.info(
                        f"[trace:dual-read-confirmed:{quote_id}]   "
                        f"id={_oa.get('id')} value={_oa.get('value')} label={_oa.get('label')}"
                    )
                _commercial_attrs = build_commercial_attrs(
                    analysis=_ctx_analysis,
                    dual_result=_saved_dual,
                    operator_answers=_op_answers,
                )
                log_build_commercial_attrs(
                    quote_id, flow="dual-read-confirmed", result=_commercial_attrs,
                )
                # PR #393 — Re-aplicar answers del contexto sobre el
                # `_confirmed_json` final. Caso Bernardi 2026-04-24: el
                # parser dejó R1/R2 sin medir; el operador los editó en la
                # card; al confirmar medidas los derivados (alzada, frentín,
                # regrueso) quedaban con los ml/perímetros viejos (null).
                #
                # Orden acordado con el operador:
                #   1. apply_answers — rescribe frentin[]/regrueso[] con
                #      ml=largo_actual; re-escribe alzada/alzada_alto_m.
                #   2. merge_alzada_tramos_into_dual_read — regenera tramos
                #      "Alzada <sector>" con perímetro actual (no-derivados).
                #   3. build_derived_isla_pieces + merge — regenera patas
                #      con el largo de isla actual.
                #   4. build_verified_context — texto con todo materializado.
                #
                # "Replace, no merge blando": cada helper pisa el kind
                # correspondiente. Ninguno hace append. Answers son fuente
                # de verdad; si el operador editó item derivado (ej: alto
                # de pata), ese cambio se pierde — debe editar la answer
                # vía reopen-context.
                from app.modules.quote_engine.dual_reader import merge_alzada_tramos_into_dual_read
                if _op_answers_ctx:
                    try:
                        _dr_before_re = json.loads(json.dumps(_confirmed_json, default=str))
                        apply_answers(_confirmed_json, _op_answers_ctx)
                        log_apply_answers(
                            quote_id,
                            flow="dual-read-confirmed/re-apply-ctx",
                            dual_before=_dr_before_re,
                            dual_after=_confirmed_json,
                            answers=_op_answers_ctx,
                        )
                    except Exception as _e_re:
                        logging.warning(
                            f"[dual-read-confirmed:{quote_id}] re-apply ctx "
                            f"answers failed: {_e_re}"
                        )

                # Materializar alzada con los largos finales (replace por
                # `_derived_kind="alzada"`).
                _alzada_active_final = bool(_confirmed_json.get("alzada"))
                _alzada_alto_final = _confirmed_json.get("alzada_alto_m")
                _confirmed_json = merge_alzada_tramos_into_dual_read(
                    _confirmed_json,
                    alto_m=_alzada_alto_final,
                    active=_alzada_active_final,
                )
                logging.info(
                    f"[trace:dual-read-confirmed:{quote_id}] re-materialized "
                    f"alzada active={_alzada_active_final} alto_m={_alzada_alto_final}"
                )

                # Materializar patas de isla con el largo actual de la isla y las
                # answers finales (replace por `_derived_kind="isla_pata"`). Solo si
                # alguna habla de patas («no» las borra); si no, las del despiece
                # —cargadas solas, contestadas ahí o editadas— quedan como están.
                if any(a.get("id") == "isla_patas" for a in _op_answers):
                    from app.modules.quote_engine.despiece_summary import _materializar_patas
                    log_build_derived_isla_pieces(
                        quote_id,
                        flow="dual-read-confirmed",
                        pieces=_materializar_patas(_confirmed_json, _op_answers),
                        warnings=[],
                    )
                # PR #386 — NO pasar `derived_pieces` a build_verified_context.
                # Las patas ya están como tramos del sector isla y se renderizan
                # naturalmente bajo `SECTOR: ISLA` en el verified_context text.
                # Si además pasáramos `derived_pieces`, Claude las vería dos
                # veces (tramos + bloque [PIEZAS DERIVADAS]) y las sumaría
                # doble al armar `calculate_quote.pieces`.
                _verified_ctx = build_verified_context(
                    _confirmed_json,
                    commercial_attrs=_commercial_attrs,
                    derived_pieces=None,
                )
                log_build_verified_context(
                    quote_id, flow="dual-read-confirmed", text=_verified_ctx,
                )
                if _q0:
                    _bd0["verified_measurements"] = _confirmed_json
                    _bd0["verified_context"] = _verified_ctx
                    _bd0.pop("plano_reemplazado", None)  # ya la revisó
                    # Guardar también los commercial_attrs estructurados
                    # para auditoría y uso futuro (ej: templates de docs).
                    _bd0["verified_commercial_attrs"] = _commercial_attrs
                    try:
                        from app.modules.quote_engine.despiece_accuracy import compute_accuracy
                        _acc = compute_accuracy(_bd0.get("dual_read_ai_original"), _confirmed_json)
                        if _acc:
                            _bd0["despiece_accuracy"] = _acc
                            logging.info(f"[despiece-accuracy:{quote_id}] {_acc}")
                    except Exception as _e_acc:
                        logging.warning(f"[despiece-accuracy] failed: {_e_acc}")
                    # PR #386 — `verified_derived_pieces` queda derivable del
                    # dual_read (tramos `_derived:true` del sector isla). No
                    # lo persistimos más para evitar doble source of truth.
                    _bd0.pop("verified_derived_pieces", None)
                    await db.execute(update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd0))
                    await db.commit()
                    log_bd_mutation(quote_id, "dual-read-confirmed", _bd0_pre, _bd0)
                logging.info(
                    f"[dual-read] Verified measurements + commercial attrs "
                    f"saved for {quote_id} (early handler). "
                    f"attrs_keys={list(_commercial_attrs.keys())}"
                )
                # Reemplazar el mensaje por un prompt que Claude entienda.
                # El verified_context entra al system prompt via build_system_prompt.
                # PR #75 — evitar que el regex de _extract_quote_info matchee
                # accidentalmente palabras en este texto. No usar "cliente"
                # ni "proyecto" literal (la regex matchea "cliente[:\s]+…"
                # y "proyecto[:\s]+…"). Fix A adicional: en este turno se
                # salta la extracción de todos modos (defensa en profundidad).
                if _bd0.get("verified_context_analysis"):
                    # El Paso 2 (formulario) ya se contestó: los datos comerciales están en el system prompt
                    # («DATOS CONFIRMADOS EN EL PASO 2»). Antes este texto decía «si falta algún dato comercial,
                    # pedilo» y el agente volvía a preguntar pileta, zócalo y localidad.
                    user_message = (
                        "El operador acaba de confirmar las medidas. "
                        "Tenés las medidas verificadas y los datos comerciales ya contestados en tu system prompt "
                        "(sección DATOS CONFIRMADOS EN EL PASO 2). No vuelvas a preguntar nada de eso. "
                        "Avanzá directo al cálculo (búsqueda de precios y calculate_quote)."
                    )
                else:
                    user_message = (
                        "El operador acaba de confirmar las medidas del plano. "
                        "Tenés las medidas verificadas en tu system prompt. "
                        "Seguí con el flujo: si falta algún dato comercial, "
                        "pedilo; si ya están todos, avanzá al Paso 2 "
                        "(búsqueda de precios y cálculo)."
                    )
                # NOTA: NO limpiamos plan_bytes — Claude necesita el plano +
                # planilla (material, pileta, ubicación) para el Paso 2. Sin
                # eso alucina (ej: reporta Silestone cuando el plano es
                # Purastone). La skip-lógica de dual_read previene re-emisión
                # de card porque verified_context ya quedó guardado arriba.
            except Exception as e:
                logging.error(f"[dual-read] Confirmation handler failed: {e}", exc_info=True)
                # Continuar con el mensaje original — Claude intentará responder

        # ── PR #79 — Handle chat-based modification of the dual_read card ──
        # Si existe un dual_read_result no confirmado + operador escribe
        # algo que parece pedir una edición (keywords agregar/sacar/modific +
        # zócalo/mesada/tramo) → procesar como patch y re-emitir la card.
        try:
            from app.modules.agent.card_editor import (
                is_card_modification_message,
                extract_card_patch,
                apply_card_patch,
                format_patch_summary,
            )
            if (
                not _just_confirmed_dual_read
                and user_message
                and not is_pure_question(user_message)
                and is_card_modification_message(user_message)
            ):
                _cm_q = await db.execute(select(Quote).where(Quote.id == quote_id))
                _cm_quote = _cm_q.scalar_one_or_none()
                _cm_bd = (_cm_quote.quote_breakdown or {}) if _cm_quote else {}
                _existing_card = _cm_bd.get("dual_read_result")
                _already_confirmed_cm = bool(
                    _cm_bd.get("verified_context") or _cm_bd.get("measurements_confirmed")
                )
                if _existing_card and not _existing_card.get("error"):
                    # PR #80 — Cualquier modificación del despiece (pre o
                    # post-confirmación) aplica el patch. Si el quote ya
                    # había pasado a Paso 2 (verified_context + material
                    # guardados), lo REVERTIMOS a Paso 1: limpiamos state
                    # post-confirmación para que el operador re-confirme
                    # el nuevo despiece y Valentina regenere Paso 2.
                    _has_paso2 = bool(
                        _cm_bd.get("material_name")
                        or _cm_bd.get("total_ars")
                        or _cm_bd.get("mo_items")
                    )
                    _reverting_from_paso2 = _already_confirmed_cm or _has_paso2
                    logging.info(
                        f"[card-editor] Modification intent for {quote_id} "
                        f"(reverting_from_paso2={_reverting_from_paso2})"
                    )
                    yield {"type": "action", "content": "✏️ Aplicando cambios al card..."}
                    _ops = await extract_card_patch(user_message, _existing_card)
                    if not _ops:
                        # Parse falló o LLM no identificó ops — preguntar de vuelta.
                        _fallback = (
                            "No entendí bien el cambio. ¿Podés detallar qué pieza "
                            "(zócalo / mesada / sector), dónde (qué tramo) y qué "
                            "medidas? Ej: 'agregá zócalo lateral_der de 0.60 ml × "
                            "0.05 m en el tramo L-retorno'."
                        )
                        yield {"type": "text", "content": _fallback}
                        yield {"type": "done", "content": ""}
                        # Persist user turn + assistant reply en historial
                        try:
                            _turn = [
                                {"role": "user", "content": [{"type": "text", "text": user_message}]},
                                {"role": "assistant", "content": _fallback},
                            ]
                            await db.execute(
                                update(Quote).where(Quote.id == quote_id).values(
                                    messages=list(_cm_quote.messages or []) + _turn
                                )
                            )
                            await db.commit()
                        except Exception as _e_t:
                            logging.warning(f"[card-editor] persist turn failed: {_e_t}")
                        return

                    _patched_card, _applied, _errors = apply_card_patch(
                        dict(_existing_card), _ops
                    )
                    # Guardar el card patcheado + limpiar Paso 2 state si
                    # estamos revirtiendo. PR #378 — la lista de campos
                    # limpiar vive en `card_editor.reset_quote_to_paso1`
                    # (reutilizada por el endpoint reopen-measurements).
                    try:
                        if _reverting_from_paso2:
                            from app.modules.agent.card_editor import reset_quote_to_paso1
                            _cm_bd_new = reset_quote_to_paso1(_cm_bd)
                        else:
                            _cm_bd_new = dict(_cm_bd)
                        _cm_bd_new["dual_read_result"] = _patched_card
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                quote_breakdown=_cm_bd_new,
                                total_ars=None if _reverting_from_paso2 else _cm_quote.total_ars,
                                total_usd=None if _reverting_from_paso2 else _cm_quote.total_usd,
                            )
                        )
                        await db.commit()
                    except Exception as _e_s:
                        logging.warning(f"[card-editor] save patched card failed: {_e_s}")

                    _summary = format_patch_summary(_applied, _errors)
                    if _reverting_from_paso2:
                        _summary = (
                            "🔄 Volvimos a Paso 1 porque cambiaste el despiece. "
                            "El Paso 2 anterior fue descartado.\n\n"
                            + _summary
                            + "\n\nConfirmá las nuevas medidas en el card para "
                            "generar el nuevo Paso 2."
                        )
                    yield {"type": "text", "content": _summary}
                    yield {
                        "type": "dual_read_result",
                        "content": json.dumps(_patched_card, ensure_ascii=False),
                    }
                    yield {"type": "done", "content": ""}

                    # Persist turn
                    try:
                        _turn = [
                            {"role": "user", "content": [{"type": "text", "text": user_message}]},
                            {"role": "assistant", "content": _summary},
                        ]
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                messages=list(_cm_quote.messages or []) + _turn
                            )
                        )
                        await db.commit()
                    except Exception as _e_t2:
                        logging.warning(f"[card-editor] persist patched turn failed: {_e_t2}")
                    return
        except Exception as e:
            logging.warning(f"[card-editor] handler exception (non-fatal): {e}", exc_info=True)
            # Fall through al flujo normal de Claude.

        _is_system_trigger = user_message and user_message.strip().startswith("[")

        # ── PR #431 — Products-only CONFIRM short-circuit ──
        # Caso DYSCON 29/04/2026 (turno 2 del operador):
        # 1. Turno 1: brief solo-piletas → PR #427 short-circuit emite
        #    Paso 2 + done. ✓
        # 2. Turno 2: operador escribe "Confirmo" para generar PDF.
        # 3. **BUG**: caía al flujo normal → Sonnet se invocaba sin
        #    tener el calc_result en su contexto (solo el markdown del
        #    Paso 2). Sonnet decidía conservadoramente re-llamar
        #    `calculate_quote` en lugar de `generate_documents` →
        #    el operador veía el Paso 2 emitido OTRA VEZ. Loop.
        #
        # Fix determinístico: si hay breakdown products_only persistido
        # Y el mensaje del operador es confirmación explícita
        # (whitelist `_user_intent`), llamamos `_execute_tool(
        # "generate_documents", ...)` directo desde código, sin pasar
        # por Sonnet. El `_canonicalize_quotes_data_from_db` reemplaza
        # los campos visuales con el calc_result canónico (incluido
        # `_quote_mode` agregado al `_VISUAL_FIELDS` en PR #424).
        #
        # **Importante**: solo dispara con `_user_intent == "confirm"`.
        # "no, cambiá la cantidad" / "agregá otra pileta" / cualquier
        # mod intent → caen al flujo normal donde Sonnet maneja la
        # modificación. La whitelist del PR #416 es estricta —
        # requiere señal explícita ("confirmo", "dale", "OK generá",
        # etc.). Esto es exactamente lo que el review feedback pidió.
        if (
            not _just_confirmed_dual_read
            and not plan_bytes
            and not (extra_files or [])
            and user_message
            and not _is_system_trigger
        ):
            try:
                _po_cf_q = await db.execute(
                    select(Quote).where(Quote.id == quote_id)
                )
                _po_cf_quote = _po_cf_q.scalar_one_or_none()
                _po_cf_bd = (
                    (_po_cf_quote.quote_breakdown or {})
                    if _po_cf_quote else {}
                )
                _po_cf_is_products = (
                    _po_cf_bd.get("_quote_mode") == "products_only"
                )
                _po_cf_intent = _user_intent(user_message)
                if _po_cf_is_products and _po_cf_intent == "confirm":
                    yield {
                        "type": "action",
                        "content": "📄 Generando PDF y Excel...",
                    }
                    # Armamos el input de generate_documents con el
                    # calc_result canónico persistido. canonicalize lo
                    # reemplaza igual, pero pasamos el shape correcto
                    # por las dudas.
                    _po_cf_quotes_input = {"quotes": [dict(_po_cf_bd)]}
                    try:
                        _po_cf_result = await self._execute_tool(
                            "generate_documents",
                            _po_cf_quotes_input,
                            quote_id=quote_id,
                            db=db,
                            conversation_history=messages,
                            current_user_message=user_message,
                        )
                    except Exception as _e_po_gen:
                        logging.warning(
                            f"[products-only-confirm] generate_documents "
                            f"crashed: {_e_po_gen}. Falling back to normal flow."
                        )
                        _po_cf_result = None

                    if isinstance(_po_cf_result, dict) and _po_cf_result.get("ok"):
                        # Persist assistant turn con el resumen + links.
                        _po_cf_msg_lines = ["✅ PDF y Excel generados."]
                        for _doc_key, _doc_label in (
                            ("pdf_url", "PDF"),
                            ("excel_url", "Excel"),
                            ("drive_url", "Drive"),
                        ):
                            _doc_val = _po_cf_result.get(_doc_key)
                            if _doc_val:
                                _po_cf_msg_lines.append(
                                    f"- {_doc_label}: {_doc_val}"
                                )
                        _po_cf_msg = "\n".join(_po_cf_msg_lines)
                        yield {"type": "text", "content": _po_cf_msg}
                        try:
                            await db.execute(
                                update(Quote).where(
                                    Quote.id == quote_id
                                ).values(
                                    messages=list(_po_cf_quote.messages or []) + [
                                        {"role": "user", "content": user_message},
                                        {"role": "assistant", "content": _po_cf_msg},
                                    ]
                                )
                            )
                            await db.commit()
                        except Exception as _e_po_persist_cf:
                            logging.warning(
                                f"[products-only-confirm] persist failed: "
                                f"{_e_po_persist_cf}"
                            )
                        logging.info(
                            f"[products-only-confirm] short-circuit OK "
                            f"for {quote_id}"
                        )
                        # Yield done — sin esto, frontend timeoutea
                        # (mismo bug del PR #430 — siempre emit done
                        # antes del return).
                        yield {"type": "done", "content": ""}
                        return
                    elif isinstance(_po_cf_result, dict):
                        # generate_documents rebotó (validator, error, etc).
                        # NO short-circuit — caemos al flujo normal donde
                        # Sonnet maneja el error como en cualquier quote.
                        logging.warning(
                            f"[products-only-confirm] generate_documents "
                            f"rejected: {_po_cf_result.get('error', '?')}. "
                            f"Fallback normal flow."
                        )
            except Exception as _e_po_cf_outer:
                logging.warning(
                    f"[products-only-confirm] outer crashed: "
                    f"{_e_po_cf_outer}. Fallback normal flow."
                )

        # ── PR #427 — Products-only short-circuit ──
        # Caso DYSCON 29/04/2026: brief "Pileta Johnson E50 × 32, sin MO,
        # sin flete, descuento 5%". El flujo normal (text-parser →
        # context_analysis → despiece) es ruidoso e inútil para
        # cotizaciones de producto suelto:
        # - Genera "Análisis de contexto" con frentin/regrueso/mesadas
        #   inventadas (alucinación del LLM Haiku).
        # - Emite card de despiece editable con piezas que no
        #   corresponden.
        # - Ridireccionando todo al modo products_only del calculator
        #   solo después de un Paso 2 confuso.
        #
        # Detector + parser determinísticos (3 señales: "solo producto"
        # + "sin MO" + producto pileta/bacha). Cuando dispara, llamamos
        # `calculate_quote` directo, emitimos `_paso2_rendered` al
        # stream y cerramos el turno. Mismo patrón que el PASO 2
        # short-circuit del while loop más abajo.
        #
        # Skipea si: hay plano adjunto, hay system trigger, ya existe
        # card previa, o el detector NO dispara → fallback al flujo
        # normal sin tocar nada.
        if (
            not _just_confirmed_dual_read
            and not plan_bytes
            and not (extra_files or [])
            and user_message
            and not _is_system_trigger
        ):
            try:
                from app.modules.quote_engine.products_only_detector import (
                    is_products_only_brief,
                    parse_products_brief,
                )
                if is_products_only_brief(user_message):
                    parsed_po = parse_products_brief(user_message)
                    if parsed_po:
                        # Quote check — no re-disparar si ya hay breakdown
                        # products_only persistido (operador re-envía el
                        # mismo brief o reload del chat).
                        _po_q = await db.execute(
                            select(Quote).where(Quote.id == quote_id)
                        )
                        _po_quote = _po_q.scalar_one_or_none()
                        _po_bd = (
                            (_po_quote.quote_breakdown or {})
                            if _po_quote else {}
                        )
                        _po_already = bool(
                            _po_bd.get("_quote_mode") == "products_only"
                        )
                        if not _po_already and _po_quote is not None:
                            yield {
                                "type": "action",
                                "content": "🛒 Cotización solo producto detectada — calculando...",
                            }
                            # Heredar client_name/project del quote si el
                            # parser no los encontró en el brief.
                            if not parsed_po.get("client_name"):
                                parsed_po["client_name"] = (
                                    _po_quote.client_name or "DYSCON S.A."
                                )
                            if not parsed_po.get("project"):
                                parsed_po["project"] = (
                                    _po_quote.project or "Cotización productos"
                                )
                            try:
                                from app.modules.quote_engine.calculator import (
                                    build_deterministic_paso2,
                                    calculate_quote as _calc_po,
                                )
                                _po_result = _calc_po(parsed_po)
                            except Exception as _e_po_calc:
                                logging.warning(
                                    f"[products-only] calculate_quote crashed: "
                                    f"{_e_po_calc}. Falling back to normal flow."
                                )
                                _po_result = {"ok": False, "error": str(_e_po_calc)}

                            if _po_result.get("ok"):
                                # Build deterministic Paso 2 + persistir
                                _po_result["_paso2_rendered"] = (
                                    build_deterministic_paso2(_po_result)
                                )
                                _po_result["quote_id"] = quote_id

                                # Persistir breakdown + columnas dedicadas
                                # (cliente/proyecto) para que aparezca en
                                # dashboard listado desde el turno 1.
                                # PR #428 — material descriptivo en el
                                # listado del dashboard. Antes era "" →
                                # se mostraba como "—" en la columna
                                # material y el operador no podía
                                # identificar qué cotización era. PR #434:
                                # usamos `resolve_material_label_for_db`
                                # — mismo helper que los handlers de
                                # calculate_quote y generate_documents,
                                # garantía de que el label sea consistente
                                # en cualquier ruta de persistencia.
                                from app.modules.quote_engine.products_only_detector import (
                                    resolve_material_label_for_db,
                                )
                                _po_label = resolve_material_label_for_db(_po_result)
                                _po_persist = {
                                    "quote_breakdown": dict(_po_result),
                                    "total_ars": _po_result.get("total_ars", 0),
                                    "total_usd": 0,
                                    "material": _po_label,
                                }
                                if parsed_po.get("client_name"):
                                    _po_persist["client_name"] = parsed_po["client_name"]
                                if parsed_po.get("project"):
                                    _po_persist["project"] = parsed_po["project"]
                                try:
                                    await db.execute(
                                        update(Quote).where(
                                            Quote.id == quote_id
                                        ).values(**_po_persist)
                                    )
                                    # Emit + persist assistant turn
                                    _po_paso2 = _po_result.get("_paso2_rendered", "")
                                    if _po_paso2:
                                        yield {
                                            "type": "text",
                                            "content": _po_paso2,
                                        }
                                        await db.execute(
                                            update(Quote).where(
                                                Quote.id == quote_id
                                            ).values(
                                                messages=list(_po_quote.messages or []) + [
                                                    {"role": "user", "content": user_message},
                                                    {"role": "assistant", "content": _po_paso2},
                                                ]
                                            )
                                        )
                                    await db.commit()
                                    logging.info(
                                        f"[products-only] short-circuit OK "
                                        f"for {quote_id}: qty={parsed_po['pileta_qty']}, "
                                        f"sku={parsed_po['pileta_sku']}, "
                                        f"total={_po_result.get('total_ars')}"
                                    )
                                    # PR #430 — bug crítico observado en
                                    # prod (caso DYSCON 29/04/2026): el
                                    # frontend espera un evento `done`
                                    # para cerrar el stream SSE limpio,
                                    # des-bloquear el composer y permitir
                                    # al operador escribir "Confirmo".
                                    # Sin esto, el frontend timeoutea
                                    # ("⚠️ servicio saturado"), interpreta
                                    # el cierre como falla y vuelve al
                                    # listado. Operador no puede confirmar.
                                    # Todos los otros short-circuits del
                                    # archivo emiten `done` — este se
                                    # olvidó en PR #427.
                                    yield {"type": "done", "content": ""}
                                    return  # ← end turn, NO contexto/despiece
                                except Exception as _e_po_persist:
                                    logging.warning(
                                        f"[products-only] persist failed: "
                                        f"{_e_po_persist}. Continuing to normal flow."
                                    )
                            else:
                                # calc rebotó (ej: SKU no encontrado).
                                # NO short-circuit — caemos al flujo normal
                                # para que Sonnet maneje el error.
                                logging.warning(
                                    f"[products-only] calc rejected: "
                                    f"{_po_result.get('error')}. Fallback normal."
                                )
            except Exception as _e_po_outer:
                logging.warning(
                    f"[products-only] detector/parser crashed: "
                    f"{_e_po_outer}. Fallback normal flow."
                )

        # ── Text-only brief → emit card editable ──
        # Si no hay archivos adjuntos pero el operador mandó texto con medidas,
        # parseamos el texto y emitimos la MISMA card que dual_read. Así el
        # despiece editable es SIEMPRE el puente obligatorio antes del cálculo,
        # independientemente de si el input fue visual (plano) o textual.
        #
        # Condiciones:
        # - No hay plan_bytes ni extra_files (input 100% texto)
        # - No es un trigger de sistema ([DUAL_READ_CONFIRMED], [SYSTEM_TRIGGER])
        # - No hay card previa ya emitida ni medidas confirmadas (dedup)
        # - El parser devuelve ≥1 mesada válida
        if (
            not _just_confirmed_dual_read
            and not plan_bytes
            and not (extra_files or [])
            and user_message
            and not _is_system_trigger
        ):
            try:
                _tp_q = await db.execute(select(Quote).where(Quote.id == quote_id))
                _tp_quote = _tp_q.scalar_one_or_none()
                _tp_bd = (_tp_quote.quote_breakdown or {}) if _tp_quote else {}
                _tp_has_card = bool(_tp_bd.get("dual_read_result"))
                _tp_confirmed = bool(
                    _tp_bd.get("verified_context") or _tp_bd.get("measurements_confirmed")
                )
            except Exception:
                _tp_quote = None
                _tp_bd = {}
                _tp_has_card = False
                _tp_confirmed = False

            if _tp_quote is not None and not _tp_has_card and not _tp_confirmed:
                # Sprint 4 audit-text-only-instrumentation · Bug 2 fix.
                # Antes: text-only flow corría parse_brief_to_card +
                # build_context_analysis + persistencia + return early SIN
                # emitir ningún `log_event` → audit log mostraba "2 events,
                # 0 tool types" engañoso (quote.created + chat.message_sent
                # solamente). Ahora instrumentamos 4 puntos: started + completed
                # del text_parse, started + completed del context_analysis,
                # y quote_breakdown.mutated cuando persistimos.
                import time as _t_audit
                _text_parse_start = _t_audit.monotonic()
                # Varios materiales → un presupuesto por material, cada uno con SU brief. Este presupuesto
                # se queda con la primera sección; las demás se crean más abajo.
                _mm_split = None
                _mm_original = user_message
                _plazo_operador = None
                _sibs: list = []
                try:
                    from app.modules.quote_engine.brief_splitter import RepartoInvalido, split_pedido
                    # Por material/ambiente si se puede; si no, UN ambiente con todo el brief (nunca la pantalla de antes).
                    _mm_split = await split_pedido(user_message)
                except RepartoInvalido:
                    # El modelo no pudo repartir los renglones por material: no se cotiza NADA (el baño no puede salir con el
                    # material de la cocina). El operador aclara y vuelve a mandar.
                    yield {"type": "text", "content": (
                        "No pude separar el pedido por material con seguridad, así que no cotizo nada todavía. "
                        "Escribime qué renglones van con cada material (por ejemplo «cocina en Silestone Blanco Norte, "
                        "baño en Granito Negro Brasil») y lo armo.")}
                    yield {"type": "done", "content": ""}
                    return
                except Exception as _e_split:  # noqa: BLE001
                    logging.warning(f"[brief-splitter] no se pudo evaluar: {_e_split}")
                if _mm_split is not None:
                    user_message = _mm_split.section_text(0)
                if _mm_split is not None and len(_mm_split.secciones) > 1:
                    yield {
                        "type": "action",
                        "content": f"🧩 El pedido tiene {len(_mm_split.secciones)} materiales: armo un presupuesto por cada uno...",
                    }
                try:
                    from app.modules.quote_engine.text_parser import parse_brief_to_card
                    _info_hint = _extract_quote_info(user_message)
                    # El plazo y el cliente vienen del pedido entero (los chips están en el texto original; la
                    # sección 0 puede haberlos perdido).
                    _info_pedido = _extract_quote_info(_mm_original) if _mm_split is not None else _info_hint
                    _plazo_operador = _info_pedido.get("plazo") or _info_hint.get("plazo")
                    _obra_explicita_tp = bool(re.search(r"(?i)\b(obra|proyecto)\s*:", _mm_original or ""))
                    if _mm_split is not None and _mm_split.secciones[0].ambiente_clave:
                        # Pedido por ambiente: la obra es la del pedido («{cliente} - {localidad}»), nunca el nombre de
                        # la sección ni el chip «Ambiente» del Paso 1. Se resuelve al guardar, con la localidad leída.
                        if not _obra_explicita_tp:
                            _info_hint.pop("project", None)
                        # El material de la sección ya viene resuelto contra el catálogo: manda sobre lo que la
                        # extracción por texto saque del renglón («granito negro boreal y» con la «y» pegada).
                        if _mm_split.secciones[0].material:
                            _info_hint["material"] = _mm_split.secciones[0].material
                    # Una «Obra:» / «Proyecto:» escrita por el operador no se pisa con el título del sector.
                    elif _mm_split is not None and _mm_split.secciones[0].nombre and not _obra_explicita_tp:
                        _info_hint["project"] = _mm_split.secciones[0].nombre
                    await _audit(
                        db=db,
                        event_type="text_parse.started",
                        source="agent",
                        summary=f"Text-only brief parse started · msg_chars={len(user_message or '')}",
                        quote_id=quote_id,
                        payload={
                            "message_chars": len(user_message or ""),
                            "client_hint": _info_hint.get("client_name") or None,
                            "material_hint": _info_hint.get("material") or None,
                            "project_hint": _info_hint.get("project") or None,
                        },
                    )
                    yield {"type": "action", "content": "📐 Leyendo medidas del texto..."}
                    _text_card = await parse_brief_to_card(
                        user_message,
                        _info_hint.get("material", "") or "",
                        _info_hint.get("project", "") or "",
                    )
                    _text_parse_elapsed_ms = int((_t_audit.monotonic() - _text_parse_start) * 1000)
                    await _audit(
                        db=db,
                        event_type="text_parse.completed",
                        source="agent",
                        summary=(
                            f"Text-only brief parse completed · "
                            f"tramos={len((_text_card or {}).get('sectores', [{}])[0].get('tramos', [])) if _text_card else 0}"
                        ),
                        quote_id=quote_id,
                        payload={
                            "ok": bool(_text_card),
                            "sectores_count": len((_text_card or {}).get("sectores", [])) if _text_card else 0,
                        },
                        elapsed_ms=_text_parse_elapsed_ms,
                        success=bool(_text_card),
                    )
                except Exception as _e_tp:
                    logging.warning(f"[text-parse] parse_brief_to_card failed: {_e_tp}")
                    _text_card = None
                    _text_parse_elapsed_ms = int((_t_audit.monotonic() - _text_parse_start) * 1000)
                    # commit=True · si parse_brief_to_card falla, _text_card=None
                    # hace skip del bloque persist (no hay db.commit posterior). Sin
                    # commit acá, el event de fallo se perdería.
                    await _audit(
                        db=db,
                        event_type="text_parse.completed",
                        source="agent",
                        summary=f"Text-only brief parse failed: {_e_tp}",
                        quote_id=quote_id,
                        payload={"ok": False},
                        elapsed_ms=_text_parse_elapsed_ms,
                        commit=True,
                        success=False,
                        error_message=str(_e_tp)[:500],
                    )

                if not _text_card and _mm_split is not None and _mm_split.secciones[0].ambiente_clave:
                    # El primer ambiente del brief no trae medidas («vanitory, después te paso la medida»): no se pierde.
                    from app.modules.agent.material_siblings import card_sin_medidas
                    _text_card = card_sin_medidas(_mm_split.secciones[0])
                if _text_card and _mm_split is not None and len(_mm_split.secciones) > 1:
                    try:
                        from app.modules.agent.material_siblings import create_material_siblings
                        from app.modules.quote_engine.context_analyzer import build_context_analysis as _bca
                        _sib_cfg = {
                            "default_zocalo_height": _cfg("measurements.default_zocalo_height", 0.05),
                            "default_payment": _forma_pago_defecto(),
                            "default_delivery_days": _plazo_defecto(),
                        }
                        yield {"type": "action", "content": "🧩 Armando los presupuestos de los otros materiales..."}
                        _sibs, _sibs_failed = await create_material_siblings(
                            db, _mm_split,
                            {"id": quote_id, "client_name": _info_hint.get("client_name") or _tp_quote.client_name,
                             "project": _info_hint.get("project"), "localidad": getattr(_tp_quote, "localidad", None),
                             "source": getattr(_tp_quote, "source", None), "plazo": _plazo_operador},
                            original_text=_mm_original,
                            parse_card=parse_brief_to_card, build_context=_bca,
                            extract_info=_extract_quote_info, cfg=_sib_cfg,
                        )
                        _text_card["otros_presupuestos"] = [
                            {"id": x["id"], "material": x["material"], "nombre": x["nombre"]} for x in _sibs
                        ]
                        if _sibs_failed:
                            _text_card["otros_presupuestos_fallidos"] = _sibs_failed
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(quote_kind="obra_material")
                        )
                        await db.commit()
                        logging.info(f"[material-siblings] {quote_id}: creados {len(_sibs)} (fallidos {_sibs_failed})")
                    except Exception as _e_sib:  # noqa: BLE001
                        logging.warning(f"[material-siblings] no se pudieron crear: {_e_sib}")
                        _text_card["otros_presupuestos_fallidos"] = [s.nombre or s.material for s in _mm_split.secciones[1:]]

                if _text_card:
                    # Apply metadata hints to Quote columns
                    _persist_update = {}
                    if _info_hint.get("client_name") and not _tp_quote.client_name:
                        _persist_update["client_name"] = _info_hint["client_name"]
                    _tp_pj_inferred = isinstance(_tp_bd, dict) and _tp_bd.get("project_source") == "inferred"
                    _tp_pj_overridden = False
                    if _info_hint.get("project") and (not _tp_quote.project or _tp_pj_inferred):
                        _persist_update["project"] = _info_hint["project"]
                        _tp_pj_overridden = bool(_tp_quote.project)
                    if _info_hint.get("material") and not _tp_quote.material:
                        _persist_update["material"] = _info_hint["material"]

                    # PR G (parity) — mismo gate que el flujo de plano: si no
                    # hay verified_context_analysis, emitir primero la card
                    # de contexto (datos detectados + asunciones + preguntas
                    # bloqueantes) y persistir el dual_read_result en DB para
                    # levantarlo cuando el operador confirme.
                    _context_already_confirmed_tp = bool(
                        _tp_bd.get("verified_context_analysis")
                    )
                    if not _context_already_confirmed_tp:
                        try:
                            from app.modules.quote_engine.context_analyzer import (
                                build_context_analysis,
                            )
                            _cfg_tp = {
                                # sprint-4/zocalo-config-unification: idem site 1 ·
                                # leer measurements.* (bloque que edita /configuracion),
                                # no ai_engine.* · fallback master D'Angelo 0.05 (5cm).
                                "default_zocalo_height": _cfg(
                                    "measurements.default_zocalo_height", 0.05
                                ),
                                "default_payment": _forma_pago_defecto(),
                                "default_delivery_days": _plazo_defecto(),
                            }
                            _ctx_quote_tp = {
                                "client_name": _persist_update.get("client_name")
                                    or _tp_quote.client_name,
                                "project": _persist_update.get("project")
                                    or _tp_quote.project,
                                "material": _persist_update.get("material")
                                    or _tp_quote.material,
                                "localidad": getattr(_tp_quote, "localidad", None),
                                "is_building": getattr(_tp_quote, "is_building", False),
                            }
                            _ctx_analysis_start = _t_audit.monotonic()
                            await _audit(
                                db=db,
                                event_type="context_analysis.started",
                                source="agent",
                                summary="Text-only context analysis started",
                                quote_id=quote_id,
                                payload={"path": "text_only"},
                            )
                            _context_tp = await build_context_analysis(
                                user_message or "", _ctx_quote_tp, _text_card, _cfg_tp
                            )
                            _ctx_analysis_elapsed_ms = int((_t_audit.monotonic() - _ctx_analysis_start) * 1000)
                        except Exception as _e_ctx_tp:
                            logging.warning(
                                f"[text-parse] build_context_analysis failed: {_e_ctx_tp}"
                            )
                            _context_tp = None
                            # commit=True · si build_context_analysis falla, no hay
                            # db.commit posterior (skip del bloque persist por
                            # _context_tp=None). Sin commit, este event de fallo se
                            # perdería.
                            await _audit(
                                db=db,
                                event_type="context_analysis.pending",
                                source="agent",
                                summary=f"Text-only context analysis failed: {_e_ctx_tp}",
                                quote_id=quote_id,
                                payload={"path": "text_only", "ok": False},
                                success=False,
                                error_message=str(_e_ctx_tp)[:500],
                                commit=True,
                            )

                        if _context_tp:
                            try:
                                _persist_bd = dict(_tp_bd)
                                _persist_bd["dual_read_result"] = _text_card
                                _persist_bd.pop(lectura_fallas.CLAVE_FALLIDA, None)  # ya hay piezas
                                guardar_lectura_ia(_persist_bd, _text_card, None, "texto")
                                _persist_bd["context_analysis_pending"] = _context_tp
                                if _mm_split is not None:
                                    _persist_bd["brief_original"] = _mm_original
                                # El plazo que escribió el operador (chip del Paso 1 o «Plazo:» del brief) manda sobre
                                # el del taller y sobre lo que invente el modelo (#596). Vale para todo el pedido.
                                from app.modules.agent.material_siblings import poner_plazo_del_operador
                                poner_plazo_del_operador(_persist_bd, _plazo_operador)
                                # Project sugerido: el brief de solo texto no
                                # persiste analysis.project y el calculator
                                # rechaza project vacío. Marcado "inferred".
                                from app.modules.quote_engine.project_inference import (
                                    resolve_project_for_persist,
                                )
                                _brief_tp = _context_tp.get("_brief_analysis_raw") or {}
                                _por_ambiente = _mm_split is not None and bool(_mm_split.secciones[0].ambiente_clave)
                                _pj_res = None if _por_ambiente else resolve_project_for_persist(
                                    _brief_tp,
                                    current_project=_tp_quote.project,
                                    pending_project=_persist_update.get("project"),
                                    client_name=(
                                        _persist_update.get("client_name")
                                        or _tp_quote.client_name
                                        or (_brief_tp.get("client_name") if isinstance(_brief_tp, dict) else None)
                                    ),
                                    material=(
                                        (_brief_tp.get("material") if isinstance(_brief_tp, dict) else None)
                                        or _persist_update.get("material")
                                        or _tp_quote.material
                                    ),
                                )
                                if _tp_pj_overridden:
                                    # El operador dio la obra: deja de ser inferred.
                                    _persist_bd.pop("project_source", None)
                                if _pj_res:
                                    _persist_update["project"] = _pj_res[0]
                                    if _pj_res[1] == "inferred":
                                        _persist_bd["project_source"] = "inferred"
                                # La localidad del pedido: la que ya tiene el presupuesto (la escribió el operador) manda;
                                # si no, la que el análisis del brief encontró («Colocación en Rosario»). Se guarda como
                                # dato (columna + bd) y alimenta el flete; si el análisis no la encuentra, no se inventa.
                                from app.modules.agent.material_siblings import localidad_del_pedido
                                _loc_pedido = localidad_del_pedido(
                                    getattr(_tp_quote, "localidad", None), _tp_bd, _context_tp, _sibs)
                                _loc_es_defecto = False
                                if not _loc_pedido:
                                    from app.modules.agent.material_siblings import localidad_para_completar
                                    _loc_pedido = localidad_para_completar(
                                        _mm_original if _mm_split is not None else user_message,
                                        _persist_update.get("client_name") or _tp_quote.client_name)
                                    _loc_es_defecto = bool(_loc_pedido)
                                if _loc_pedido and (_por_ambiente or _loc_es_defecto):
                                    _reemplaza = _tp_bd.get("localidad_source") == "defecto"
                                    if _reemplaza or not (getattr(_tp_quote, "localidad", None) or "").strip():
                                        _persist_update["localidad"] = _loc_pedido
                                    _persist_bd["localidad"] = _loc_pedido
                                    if _loc_es_defecto:
                                        _persist_bd["localidad_source"] = "defecto"
                                    else:
                                        _persist_bd.pop("localidad_source", None)
                                if _por_ambiente:
                                    # Pedido por ambiente: la obra es la del pedido (`{cliente} - {localidad}`), igual que en
                                    # sus hermanos. Nunca «cliente - material».
                                    from app.modules.agent.material_siblings import ambiente_bd, aplicar_obra_del_pedido
                                    _persist_bd["ambiente"] = ambiente_bd(_mm_split.secciones[0])
                                    aplicar_obra_del_pedido(
                                        _persist_update, _persist_bd, _mm_original, _info_hint,
                                        {"client_name": _persist_update.get("client_name") or _tp_quote.client_name,
                                         "localidad": _loc_pedido},
                                        _context_tp,
                                    )
                                    # Una obra que ya tenía el presupuesto (la puso el operador) no se pisa con la
                                    # del pedido: ahora TODO pedido nuevo pasa por acá, también el de un solo ambiente.
                                    _obra_previa = (_tp_quote.project or "").strip()
                                    if _obra_previa and _tp_bd.get("project_source") != "inferred":
                                        from app.modules.agent.material_siblings import poner_obra_en_contexto
                                        _persist_update["project"] = _obra_previa
                                        _persist_bd.pop("project_source", None)
                                        poner_obra_en_contexto(_context_tp, _obra_previa)
                                if _persist_bd.get("ambiente"):
                                    # Lo que el pedido ya dice (pileta, zócalo, anafe) no se vuelve a preguntar.
                                    try:
                                        from app.modules.quote_engine.precarga_plano import precargar
                                        precargar(_persist_bd, _persist_update, [user_message or ""])
                                    except Exception:  # noqa: BLE001 — sin precarga se pregunta, como antes
                                        logging.exception(f"[precarga-pedido] {quote_id}")
                                _persist_update["quote_breakdown"] = _persist_bd
                                # PR #379 — JSON real en content para que el
                                # chat reconstruya la card al reabrir.
                                _persist_update["messages"] = list(
                                    _tp_quote.messages or []
                                ) + [
                                    {
                                        "role": "user",
                                        "content": [
                                            {"type": "text", "text": user_message}
                                        ],
                                    },
                                    {
                                        "role": "assistant",
                                        "content": f"__CONTEXT_ANALYSIS__{json.dumps(_context_tp, ensure_ascii=False)}",
                                    },
                                ]
                                await db.execute(
                                    update(Quote)
                                    .where(Quote.id == quote_id)
                                    .values(**_persist_update)
                                )
                                if _por_ambiente and _loc_pedido and _sibs:
                                    from app.modules.agent.material_siblings import guardar_localidad_en_hermanos
                                    await guardar_localidad_en_hermanos(db, quote_id, _loc_pedido, _loc_es_defecto)
                                await db.commit()
                                await _audit(
                                    db=db,
                                    event_type="quote_breakdown.mutated",
                                    source="agent",
                                    summary=(
                                        f"Breakdown mutated (text-only) · keys=["
                                        "dual_read_result,context_analysis_pending]"
                                    ),
                                    quote_id=quote_id,
                                    payload={
                                        "path": "text_only",
                                        "mutated_keys": [
                                            "dual_read_result",
                                            "context_analysis_pending",
                                        ],
                                        "column_updates": list(_persist_update.keys()),
                                    },
                                )
                            except Exception as _e_pp_ctx:
                                logging.warning(
                                    f"[text-parse] persist context failed: {_e_pp_ctx}"
                                )
                            logging.info(
                                f"[text-parse] emitted context_analysis for {quote_id}"
                            )
                            # Sprint 4 audit-instrumentation-gap-fix · commit=True
                            # CRÍTICO. `log_event` por default usa commit=False (deja
                            # el event en la transaction abierta para rollback safety).
                            # En este path, después del `db.commit()` del Quote update
                            # (línea 2987), el `quote_breakdown.mutated` (línea ~2988)
                            # y este `context_analysis.pending` quedan en transaction
                            # SIN commit. Luego `yield` + `return` (3038-3039) cierra
                            # el generator y `get_db()` cierra la session sin commit →
                            # ambos events se rollean. PR #480 los registró pero nunca
                            # se persistían. `commit=True` acá flushea AMBOS events
                            # (mutated + pending) porque son la única escritura
                            # pendiente. Equivalente a `await db.commit()` explícito.
                            await _audit(
                                db=db,
                                event_type="context_analysis.pending",
                                source="agent",
                                summary=(
                                    f"Text-only context pending · "
                                    f"{len(_context_tp.get('data_known') or [])} known · "
                                    f"{len(_context_tp.get('assumptions') or [])} assumptions · "
                                    f"{len(_context_tp.get('pending_questions') or [])} questions"
                                ),
                                quote_id=quote_id,
                                payload={
                                    "path": "text_only",
                                    "data_known_count": len(_context_tp.get("data_known") or []),
                                    "assumptions_count": len(_context_tp.get("assumptions") or []),
                                    "pending_questions_count": len(
                                        _context_tp.get("pending_questions") or []
                                    ),
                                },
                                elapsed_ms=_ctx_analysis_elapsed_ms,
                                commit=True,
                            )
                            yield {
                                "type": "context_analysis",
                                "content": json.dumps(_context_tp, ensure_ascii=False),
                            }
                            yield {"type": "done", "content": ""}
                            return

                    # Flujo legacy / fallback — sin context_analysis:
                    # emitimos el dual_read_result directo (igual que antes).
                    try:
                        _persist_bd = dict(_tp_bd)
                        _persist_bd["dual_read_result"] = _text_card
                        _persist_bd.pop(lectura_fallas.CLAVE_FALLIDA, None)  # ya hay piezas
                        guardar_lectura_ia(_persist_bd, _text_card, None, "texto")
                        _persist_update["quote_breakdown"] = _persist_bd
                        # PR #379 — JSON real de la card para reconstrucción
                        # al reabrir el quote.
                        _persist_update["messages"] = list(_tp_quote.messages or []) + [
                            {"role": "user", "content": [{"type": "text", "text": user_message}]},
                            {
                                "role": "assistant",
                                "content": f"__DUAL_READ__{json.dumps(_text_card, ensure_ascii=False)}",
                            },
                        ]
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(**_persist_update)
                        )
                        await db.commit()
                    except Exception as _e_pp:
                        logging.warning(f"[text-parse] persist failed: {_e_pp}")
                    logging.info(
                        f"[text-parse] emitted card with {len(_text_card['sectores'][0]['tramos'])} "
                        f"tramos for {quote_id}"
                    )
                    yield {
                        "type": "dual_read_result",
                        "content": json.dumps(_text_card, ensure_ascii=False),
                    }
                    yield {"type": "done", "content": ""}
                    return
                # Si parsing devolvió None → sigue al flujo normal; el LLM
                # verá el mensaje y pedirá medidas con formato en su respuesta.

        # Build system prompt per request with contextual loading
        has_plan = plan_bytes is not None and plan_filename is not None

        # ── Building detection: DB flag (sticky) > history > current message ──
        # Once a quote enters building mode, it stays there for all turns.
        is_building = False
        _auto_advance_visual = False  # Set to True when page confirmed → skip to while loop
        try:
            _bq = await db.execute(select(Quote).where(Quote.id == quote_id))
            _bquote = _bq.scalar_one_or_none()
            if _bquote and _bquote.is_building:
                is_building = True
        except Exception:
            pass
        # If not in DB, detect from current message
        if not is_building:
            is_building = _detect_building(user_message)
        # If not in current message, scan conversation history
        if not is_building and messages:
            for msg in messages:
                if msg.get("role") == "user":
                    c = msg.get("content", "")
                    text_parts = []
                    if isinstance(c, str):
                        text_parts.append(c)
                    elif isinstance(c, list):
                        for blk in c:
                            if isinstance(blk, dict) and blk.get("type") == "text":
                                text_parts.append(blk.get("text", ""))
                    for part in text_parts:
                        if _detect_building(part) or "EDIFICIO PRE-CALCULADO" in part or "EDIFICIO — PASO 1" in part:
                            is_building = True
                            break
                if is_building:
                    break
        # Persist to DB so future turns don't need to re-scan
        if is_building:
            try:
                await db.execute(update(Quote).where(Quote.id == quote_id).values(is_building=True))
                await db.commit()
            except Exception:
                pass

        system_prompt = build_system_prompt(has_plan=has_plan, is_building=is_building, user_message=user_message, conversation_history=messages)
        # Lo que el operador ya contestó en el Paso 2 (localidad, pileta, zócalo por ambiente…): que no se repregunte.
        try:
            from app.modules.quote_engine.context_requirements import bloque_datos_confirmados

            _q_ctx = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
            _bloque = bloque_datos_confirmados(_q_ctx) if _q_ctx is not None else ""
            if _bloque:
                system_prompt = [*system_prompt, {"type": "text", "text": _bloque}]
        except Exception as _e_bc:  # noqa: BLE001
            logging.warning(f"[datos-confirmados] no se pudo armar el bloque: {_e_bc}")

        # ── Operator web: 1 material / 1 presupuesto guardrail ──
        # If the fresh brief mentions 2+ distinct canonical materials (and the
        # quote has not locked a material yet), interrupt and ask which one to
        # use. The chatbot flow (/api/v1/quote) does NOT pass through here and
        # keeps its multi-material array support intact.
        #
        # Fail-open: detector only flags when it is sure (full canonical names
        # or valid SKUs). Partial words like "blanco"/"norte" do not trigger.
        try:
            from app.modules.agent.material_detector import detect_materials_in_brief

            _mm_quote_row = await db.execute(select(Quote).where(Quote.id == quote_id))
            _mm_q = _mm_quote_row.scalar_one_or_none()
            _mm_has_material = bool(_mm_q and (_mm_q.material or "").strip())
            _mm_has_calc = bool(
                _mm_q
                and isinstance(_mm_q.quote_breakdown, dict)
                and _mm_q.quote_breakdown.get("calc_results")
            )
            # Skip guardrail once a material or calc exists, or if in edificio
            # flow (edificio may legitimately have multiple materials per the
            # existing building parser and runs through its own state machine).
            if not is_building and not _mm_has_material and not _mm_has_calc:
                _detected = detect_materials_in_brief(user_message)
                if len(_detected) >= 2:
                    _materials_list = ", ".join(_detected[:5])
                    _first = _detected[0]
                    _reply = (
                        f"Detecté {len(_detected)} materiales en el brief: "
                        f"{_materials_list}.\n\n"
                        f"Regla: 1 material = 1 presupuesto.\n"
                        f"¿Procedo con **{_first}**? "
                        f"Para los demás materiales generá un presupuesto nuevo."
                    )
                    try:
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                messages=list(_mm_q.messages or []) + [
                                    {"role": "user", "content": [{"type": "text", "text": user_message}]},
                                    {"role": "assistant", "content": [{"type": "text", "text": _reply}]},
                                ],
                            )
                        )
                        await db.commit()
                    except Exception as _e_persist:
                        logging.warning(f"[multi-material] failed to persist reply: {_e_persist}")
                    logging.info(
                        f"[multi-material] operator brief mentioned {len(_detected)} materials "
                        f"for quote {quote_id}: {_detected}"
                    )
                    yield {"type": "text", "content": _reply}
                    yield {"type": "done", "content": ""}
                    return
        except Exception as _e_mm:
            # Fail-open: never let the detector block a valid flow
            logging.warning(f"[multi-material] detector error (fail-open): {_e_mm}")

        # ── Inject verified measurements if available ──
        # Con el despiece confirmado, las medidas llegan como texto (verified_context): la
        # vuelta 0 no necesita leer el plano. Ver `use_opus_after_despiece` en el loop.
        _despiece_confirmado = False
        try:
            _qr_vm = await db.execute(select(Quote).where(Quote.id == quote_id))
            _q_vm = _qr_vm.scalar_one_or_none()
            if _q_vm and _q_vm.quote_breakdown and _q_vm.quote_breakdown.get("verified_context"):
                _despiece_confirmado = True
                _vc = _q_vm.quote_breakdown["verified_context"]
                # Append to system prompt as additional context block
                system_prompt.append({"type": "text", "text": _vc, "cache_control": {"type": "ephemeral"}})
                logging.info(f"[dual-read] Injected verified measurements into system prompt ({len(_vc)} chars)")
            # Project sugerido por el sistema: el LLM no lee Quote.project.
            # Bloque SIN cache_control (tope de 4 breakpoints).
            _pj_block = _build_inferred_project_block(_q_vm)
            if _pj_block:
                system_prompt.append(_pj_block)
        except Exception:
            pass

        # ── EDIFICIO STATE MACHINE: Paso 2, 3 — all server-side ──
        # "step1_review" → confirm → render Paso 2 → "step2_quote"
        # "step2_quote"  → confirm → generate documents → "step3_done"
        if is_building and not has_plan:
            try:
                _p2q = await db.execute(select(Quote).where(Quote.id == quote_id))
                _p2quote = _p2q.scalar_one_or_none()
                _bd = _p2quote.quote_breakdown if _p2quote else None
                _building_step = _bd.get("building_step") if isinstance(_bd, dict) else None
                _is_confirmation = len(user_message.strip()) < 200

                # ── Awaiting client name: capture and resume ──
                if _building_step == "awaiting_client_name" and user_message.strip():
                    new_name = user_message.strip()
                    try:
                        _bd["building_step"] = "step2_quote"  # Resume to Paso 3
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                client_name=new_name,
                                quote_breakdown=_bd,
                                messages=list(_p2quote.messages or []) + [
                                    {"role": "user", "content": [{"type": "text", "text": new_name}]},
                                    {"role": "assistant", "content": [{"type": "text", "text": f"Cliente: {new_name}. Generando presupuestos..."}]},
                                ],
                            )
                        )
                        await db.commit()
                        # Re-read quote with updated client_name
                        _p2q = await db.execute(select(Quote).where(Quote.id == quote_id))
                        _p2quote = _p2q.scalar_one_or_none()
                        _bd = _p2quote.quote_breakdown
                        _building_step = "step2_quote"
                        # Fall through to Paso 3 below
                    except Exception as e:
                        logging.error(f"Failed to save client name: {e}")
                        yield {"type": "text", "content": "Error al guardar el nombre del cliente."}
                        yield {"type": "done", "content": ""}
                        return

                # ── VISUAL EDIFICIO: Awaiting material choice or failed page confirmation ──
                if _building_step == "awaiting_material_choice" and user_message.strip():
                    from app.modules.quote_engine.edificio_parser import (
                        compute_edificio_aggregates, validate_edificio,
                    )
                    from app.modules.quote_engine.visual_edificio_parser import (
                        validate_material_choice, resolve_material_choice,
                        build_normalized_from_visual,
                        render_visual_edificio_paso1, render_visual_edificio_choices,
                        dismiss_failed_pages,
                    )

                    pages_data = _bd.get("visual_pages_raw", [])
                    pending_actions = _bd.get("pending_actions", [])
                    msg_lower = user_message.strip().lower()

                    # ── Action: operator confirms to proceed without failed pages ──
                    if any(kw in msg_lower for kw in ["continuar sin fallidas", "seguir sin fallidas", "ignorar fallidas"]):
                        dismissed = [p.get("_page_number") for p in pages_data if p.get("_extraction_failed")]
                        pages_data = dismiss_failed_pages(pages_data)
                        _bd["visual_pages_raw"] = pages_data
                        _bd["dismissed_failed_pages"] = dismissed
                        _bd["operator_accepted_partial_extraction"] = True
                        if "failed_pages_confirmation" in pending_actions:
                            pending_actions.remove("failed_pages_confirmation")

                    # ── Action: operator chooses material ──
                    has_material_blocker = any("Material ambiguo" in b for b in _bd.get("blockers", []))
                    if has_material_blocker and not any(kw in msg_lower for kw in ["continuar sin", "seguir sin", "ignorar"]):
                        # Validate material choice against detected options
                        ok, normalized_choice, available_options = validate_material_choice(pages_data, user_message.strip())
                        if not ok:
                            opts_str = " / ".join(f"({i+1}) {o}" for i, o in enumerate(available_options))
                            response = (
                                f"No pude mapear \"{user_message.strip()}\" a un material válido.\n\n"
                                f"Las opciones detectadas son:\n{opts_str}\n\n"
                                f"Indicá el material exacto o el número de opción."
                            )
                            try:
                                await db.execute(
                                    update(Quote).where(Quote.id == quote_id).values(
                                        quote_breakdown=_bd,
                                        messages=list(_p2quote.messages or []) + [
                                            {"role": "user", "content": [{"type": "text", "text": user_message}]},
                                            {"role": "assistant", "content": [{"type": "text", "text": response}]},
                                        ],
                                    )
                                )
                                await db.commit()
                            except Exception as e:
                                logging.error(f"Failed to save invalid material choice: {e}")
                            yield {"type": "text", "content": response}
                            yield {"type": "done", "content": ""}
                            return
                        # Valid choice — resolve
                        pages_data = resolve_material_choice(pages_data, normalized_choice)
                        _bd["material_choice"] = normalized_choice
                        if "material_choice" in pending_actions:
                            pending_actions.remove("material_choice")

                    _bd["pending_actions"] = pending_actions

                    # Re-normalize and check remaining blockers
                    norm_data, visual_warnings, visual_blockers = build_normalized_from_visual(pages_data)

                    if visual_blockers:
                        # Still blockers
                        response = render_visual_edificio_choices(pages_data, visual_warnings, visual_blockers)
                        _bd["visual_pages_raw"] = pages_data
                        _bd["warnings"] = visual_warnings
                        _bd["blockers"] = visual_blockers
                    else:
                        # All clear → proceed to Paso 1 review
                        edif_summary = compute_edificio_aggregates(norm_data)
                        edif_validation = validate_edificio(norm_data, edif_summary)
                        material_choice = _bd.get("material_choice")
                        response = render_visual_edificio_paso1(
                            pages_data, norm_data, edif_summary, visual_warnings,
                            material_choice=material_choice,
                        )
                        response += "\n\n¿Confirmás las piezas y medidas?"

                        _bd["building_step"] = "step1_review"
                        _bd["summary"] = edif_summary
                        _bd["validation"] = dict(edif_validation)
                        _bd["normalized_pieces_flat"] = [dict(p) for s in norm_data.get("sections", []) for p in s.get("pieces", [])]
                        _bd["visual_pages_raw"] = pages_data
                        _bd["warnings"] = visual_warnings

                    try:
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                quote_breakdown=_bd,
                                messages=list(_p2quote.messages or []) + [
                                    {"role": "user", "content": [{"type": "text", "text": user_message}]},
                                    {"role": "assistant", "content": [{"type": "text", "text": response}]},
                                ],
                            )
                        )
                        await db.commit()
                    except Exception as e:
                        logging.error(f"Failed to save material choice state: {e}")

                    yield {"type": "text", "content": response}
                    yield {"type": "done", "content": ""}
                    return

                # ── VISUAL PAGES: Operator drew zone rectangle (Fix G) ──
                if _building_step and _building_step.endswith("_zone_selector"):
                    # Zone was already set by POST /zone-select endpoint
                    # This message is the system_trigger from frontend
                    # Just continue to extraction — zone is in quote_breakdown
                    logging.info(f"[visual-pages] Zone selector confirmed, continuing extraction")
                    # Don't return — fall through to while loop for extraction

                # ── VISUAL PAGES: Operator confirming a page ──
                elif _building_step and _building_step.startswith("visual_page_") and _building_step.endswith("_confirm"):
                    from app.modules.quote_engine.visual_quote_builder import (
                        parse_page_confirmation,
                        apply_corrections,
                        compute_visual_geometry,
                        compute_field_confidence,
                        infer_visual_services,
                        build_visual_pending_questions,
                        render_page_confirmation,
                        render_final_paso1,
                        resolve_visual_materials,
                        MaterialResolution,
                        TipologiaGeometry,
                    )
                    import re as _re_page

                    _page_match = _re_page.search(r"visual_page_(\d+)_confirm", _building_step)
                    _conf_page = int(_page_match.group(1)) if _page_match else 1
                    _page_key = str(_conf_page)
                    _page_data = _bd.get("page_data", {})
                    _pd = _page_data.get(_page_key, {})
                    _tips = _pd.get("tipologias", [])
                    _zones = _pd.get("detected_zones", [])
                    _total_pages = _bd.get("total_pages", 1)

                    action_result = parse_page_confirmation(user_message, _tips, _zones)
                    action = action_result.get("action", "unclear")

                    if action == "confirm" or action == "value_correction":
                        if action == "value_correction":
                            _tips = apply_corrections(_tips, action_result["corrections"])
                            # Recalculate geometry
                            mat_res_d = _bd.get("material_resolution", {})
                            mat_res = MaterialResolution(**mat_res_d) if mat_res_d else resolve_visual_materials("")
                            geo = compute_visual_geometry(_tips, mat_res)
                            _pd["tipologias"] = _tips
                            _pd["geometries"] = [
                                {"id": g.id, "m2_unit": g.m2_unit, "m2_total": g.m2_total,
                                 "backsplash_ml_unit": g.backsplash_ml_unit,
                                 "backsplash_m2_total": g.backsplash_m2_total,
                                 "physical_pieces_total": g.physical_pieces_total}
                                for g in geo.tipologias
                            ]

                        _pd["confirmed"] = True
                        # Learn zone_default from first confirmed page
                        if not _bd.get("zone_default") and _pd.get("selected_zone"):
                            _bd["zone_default"] = _pd["selected_zone"]["name"]

                        _pages_completed = _bd.get("pages_completed", [])
                        if _conf_page not in _pages_completed:
                            _pages_completed.append(_conf_page)
                        _bd["pages_completed"] = _pages_completed
                        _page_data[_page_key] = _pd
                        _bd["page_data"] = _page_data

                        next_page = _conf_page + 1
                        if next_page <= _total_pages:
                            _bd["current_page"] = next_page
                            _bd["building_step"] = f"visual_page_{next_page}"
                            try:
                                await db.execute(
                                    update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd)
                                )
                                await db.commit()
                            except Exception as e:
                                logging.error(f"[visual-pages] Failed to persist: {e}")
                            yield {"type": "action", "content": f"✅ Página {_conf_page} confirmada. Procesando página {next_page}..."}
                            yield {"type": "action", "content": f"📐 Analizando página {next_page}/{_total_pages}..."}

                            # Auto-advance: directly process next page without waiting for operator
                            # Inject system instruction as user message → while loop calls Claude for zone detection
                            assistant_messages.append({"role": "user", "content": [{"type": "text", "text": (
                                f"[SISTEMA] Página {_conf_page} confirmada. "
                                f"Analizar página {next_page}/{_total_pages} del PDF. "
                                f"Detectar zonas nombradas (PLANTA, CORTE, etc). Solo JSON de zones."
                            )}]})
                            _auto_advance_visual = True
                        else:
                            # ── ALL PAGES CONFIRMED → render final PASO 1 ──
                            # Build confirmed_tipologias from page_data (NOT by append)
                            all_tips = []
                            for pg in sorted(_page_data.keys(), key=lambda x: int(x)):
                                pd = _page_data[pg]
                                if pd.get("confirmed") and not pd.get("skipped"):
                                    all_tips.extend(pd.get("tipologias", []))

                            mat_res_d = _bd.get("material_resolution", {})
                            mat_res = MaterialResolution(**mat_res_d) if mat_res_d else resolve_visual_materials("")
                            geometry = compute_visual_geometry(all_tips, mat_res)
                            services = infer_visual_services(all_tips, geometry)
                            pending = build_visual_pending_questions(mat_res, services, all_tips)
                            final_text = render_final_paso1(geometry.tipologias, services, mat_res, pending)

                            _bd["building_step"] = "visual_all_confirmed"
                            _bd["confirmed_tipologias"] = all_tips
                            try:
                                await db.execute(
                                    update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd)
                                )
                                await db.commit()
                            except Exception as e:
                                logging.error(f"[visual-pages] Failed to persist final: {e}")

                            yield {"type": "text", "content": final_text}
                            yield {"type": "done", "content": ""}
                            return

                    elif action == "zone_correction":
                        new_zone = action_result["zone"]
                        _pd["selected_zone"] = new_zone
                        _pd["zone_was_auto"] = False
                        _bd["zone_default"] = new_zone["name"]
                        # Clear tipologias to force re-extraction with new zone
                        _pd.pop("tipologias", None)
                        _pd.pop("geometries", None)
                        _page_data[_page_key] = _pd
                        _bd["page_data"] = _page_data
                        _bd["building_step"] = f"visual_page_{_conf_page}"
                        try:
                            await db.execute(
                                update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd)
                            )
                            await db.commit()
                        except Exception as e:
                            logging.error(f"[visual-pages] Failed to persist zone correction: {e}")
                        yield {"type": "text", "content": f"Zona cambiada a '{new_zone['name']}'. Re-analizando..."}
                        yield {"type": "done", "content": ""}
                        return

                    elif action == "skip":
                        _pd["confirmed"] = True
                        _pd["skipped"] = True
                        _pages_completed = _bd.get("pages_completed", [])
                        if _conf_page not in _pages_completed:
                            _pages_completed.append(_conf_page)
                        _bd["pages_completed"] = _pages_completed
                        _page_data[_page_key] = _pd
                        _bd["page_data"] = _page_data

                        next_page = _conf_page + 1
                        if next_page <= _total_pages:
                            _bd["current_page"] = next_page
                            _bd["building_step"] = f"visual_page_{next_page}"
                        else:
                            _bd["building_step"] = "visual_all_confirmed"

                        try:
                            await db.execute(
                                update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd)
                            )
                            await db.commit()
                        except Exception as e:
                            logging.error(f"[visual-pages] Failed to persist skip: {e}")

                        if next_page <= _total_pages:
                            yield {"type": "action", "content": f"Página {_conf_page} salteada. Procesando página {next_page}..."}
                            assistant_messages.append({"role": "user", "content": [{"type": "text", "text": (
                                f"[SISTEMA] Página {_conf_page} salteada. "
                                f"Analizar página {next_page}/{_total_pages}. Solo JSON de zones."
                            )}]})
                            _auto_advance_visual = True
                        # Fall through to render final if last page
                    else:
                        yield {"type": "text", "content": (
                            "No entendí la respuesta. Opciones:\n"
                            "- **Confirmar**: sí / ok / dale\n"
                            "- **Corregir medida**: `DC-02 profundidad = 0.65`\n"
                            "- **Cambiar zona**: `zona = CORTE 1-1`\n"
                            "- **Sin marmolería**: skip"
                        )}
                        yield {"type": "done", "content": ""}
                        return

                # ── Skip remaining pre-loop handlers if auto-advancing visual pages ──
                if _auto_advance_visual:
                    _visual_builder_done = False  # Reset for next page processing in while loop
                    logging.info(f"[visual-pages] Auto-advance: PDF in context = {plan_bytes is not None}, strip_disabled = True")
                    # Fall through to while True loop with injected system message

                # ── PASO 3: Generate documents ──
                elif _building_step == "step2_quote" and _bd.get("paso2_calc"):
                    # Validate client_name before generating
                    if not (_p2quote.client_name or "").strip():
                        # Save state and ask for client name
                        try:
                            _bd["building_step"] = "awaiting_client_name"
                            await db.execute(
                                update(Quote).where(Quote.id == quote_id).values(
                                    quote_breakdown=_bd,
                                    messages=list(_p2quote.messages or []) + [
                                        {"role": "user", "content": [{"type": "text", "text": user_message}]},
                                        {"role": "assistant", "content": [{"type": "text", "text": "Para generar los presupuestos necesito el nombre del cliente. Escribilo y continúo."}]},
                                    ],
                                )
                            )
                            await db.commit()
                        except Exception as e:
                            logging.error(f"Failed to save awaiting_client_name state: {e}")
                        yield {"type": "text", "content": "Para generar los presupuestos necesito el nombre del cliente. Escribilo y continúo."}
                        yield {"type": "done", "content": ""}
                        return

                    from app.modules.agent.tools.document_tool import generate_edificio_documents
                    yield {"type": "action", "content": "Generando presupuestos..."}

                    paso2_calc = _bd["paso2_calc"]
                    edif_summary = _bd.get("summary", {})

                    try:
                        doc_result = await generate_edificio_documents(
                            quote_id=quote_id,
                            paso2_calc=paso2_calc,
                            summary=edif_summary,
                            client_name=_p2quote.client_name or "",
                            project=_p2quote.project or f"Proyecto Edificio {_p2quote.client_name or ''}".strip(),
                            localidad=_p2quote.localidad or "Rosario",
                        )
                    except Exception as e:
                        logging.error(f"[edificio-paso3] generate_edificio_documents crashed: {e}", exc_info=True)
                        yield {"type": "text", "content": f"Error al generar documentos: {str(e)[:300]}"}
                        yield {"type": "done", "content": ""}
                        return

                    if doc_result.get("ok"):
                        from app.modules.agent.tools.drive_tool import upload_single_file_to_drive
                        from app.core.static import OUTPUT_DIR as _OUT

                        # ── Upload each file to Drive individually + build files_v2 ──
                        files_v2_items = []
                        subfolder = f"{_p2quote.client_name or 'Edificio'}"

                        for gen in doc_result["generated"]:
                            mat = gen.get("material", "")
                            is_resumen = "RESUMEN" in mat.upper()
                            mat_key = "resumen" if is_resumen else mat.replace(" ", "_").lower()[:30]

                            for kind, url_key in [("pdf", "pdf_url"), ("excel", "excel_url")]:
                                local_url = gen.get(url_key)
                                if not local_url:
                                    continue
                                # Derive local path from URL: /files/{qid}/filename → OUTPUT_DIR/{qid}/filename
                                local_path = str(_OUT / local_url.replace("/files/", "", 1)) if local_url.startswith("/files/") else ""
                                filename = local_url.split("/")[-1] if local_url else ""

                                # Upload to Drive
                                drive_info = {}
                                if local_path:
                                    try:
                                        dr = await upload_single_file_to_drive(local_path, subfolder)
                                        if dr.get("ok"):
                                            drive_info = {
                                                "file_id": dr["file_id"],
                                                "drive_url": dr["drive_url"],
                                                "drive_download_url": dr["drive_download_url"],
                                            }
                                            gen[f"drive_{kind}_url"] = dr["drive_url"]
                                    except Exception as e:
                                        logging.warning(f"Drive upload failed for {filename}: {e}")

                                scope = "parent" if is_resumen else "child"
                                file_key = f"parent:summary_{kind}" if is_resumen else f"{mat_key}:{kind}"

                                files_v2_items.append({
                                    "kind": f"summary_{kind}" if is_resumen else kind,
                                    "scope": scope,
                                    "file_key": file_key,
                                    "owner_quote_id": quote_id if is_resumen else None,  # filled per-child below
                                    "filename": filename,
                                    "local_path": local_path,
                                    "local_url": local_url or "",
                                    **({f"drive_{k}": v for k, v in drive_info.items()} if drive_info else {}),
                                })

                            # Set drive_url on gen (legacy compat — use first Drive URL found)
                            gen["drive_url"] = gen.get("drive_pdf_url") or gen.get("drive_excel_url") or ""

                        # ── Build response ──
                        lines = ["Documentos generados:\n"]
                        for gen in doc_result["generated"]:
                            lines.append(f"📄 **{gen['material']}**")
                            if gen.get("drive_pdf_url"):
                                lines.append(f"  - [PDF en Drive]({gen['drive_pdf_url']})")
                            elif gen.get("pdf_url"):
                                lines.append(f"  - [Descargar PDF]({gen['pdf_url']})")
                            if gen.get("drive_excel_url"):
                                lines.append(f"  - [Excel en Drive]({gen['drive_excel_url']})")
                            elif gen.get("excel_url"):
                                lines.append(f"  - [Descargar Excel]({gen['excel_url']})")
                        lines.append("")
                        lines.append(f"**Total ARS: ${doc_result['grand_total_ars']:,.0f}".replace(",", ".") + "**")
                        if doc_result["grand_total_usd"]:
                            lines.append(f"**Total USD: USD {doc_result['grand_total_usd']:,.0f}".replace(",", ".") + "**")
                        paso3_response = "\n".join(lines)

                        # ── Persist to DB ──
                        try:
                            _bd["building_step"] = "step3_done"
                            _bd["files_v2"] = {"items": files_v2_items}

                            # Match generated docs to children
                            children_result = await db.execute(
                                select(Quote).where(
                                    Quote.parent_quote_id == quote_id,
                                    Quote.quote_kind == "building_child_material",
                                )
                            )
                            children = {(c.material or "").upper(): c for c in children_result.scalars().all()}

                            resumen_gen = None
                            for gen in doc_result["generated"]:
                                mat_upper = (gen.get("material") or "").upper()
                                if "RESUMEN" in mat_upper:
                                    resumen_gen = gen
                                    continue
                                child = children.get(mat_upper)
                                if not child:
                                    for cmat, cq in children.items():
                                        if mat_upper in cmat or cmat in mat_upper:
                                            child = cq
                                            break
                                if child:
                                    # Build child's own files_v2
                                    child_files = [
                                        {**item, "owner_quote_id": child.id}
                                        for item in files_v2_items
                                        if item["scope"] == "child" and item.get("filename", "").startswith(gen.get("material", "XXX")[:15])
                                    ]
                                    # Simpler match: just grab items for this material
                                    mat_key = mat_upper.replace(" ", "_").lower()[:30]
                                    child_files = [item for item in files_v2_items if item.get("file_key", "").startswith(mat_key)]
                                    for cf in child_files:
                                        cf["owner_quote_id"] = child.id

                                    child_bd = child.quote_breakdown or {}
                                    child_bd["files_v2"] = {"items": child_files}

                                    await db.execute(
                                        update(Quote).where(Quote.id == child.id).values(
                                            pdf_url=gen.get("pdf_url"),
                                            excel_url=gen.get("excel_url"),
                                            drive_url=gen.get("drive_url"),
                                            drive_pdf_url=gen.get("drive_pdf_url"),
                                            drive_excel_url=gen.get("drive_excel_url"),
                                            quote_breakdown=child_bd,
                                            status=QuoteStatus.VALIDATED,
                                        )
                                    )

                            # Update parent
                            updated_msgs = list(_p2quote.messages or []) + [
                                {"role": "user", "content": [{"type": "text", "text": user_message}]},
                                {"role": "assistant", "content": [{"type": "text", "text": paso3_response}]},
                            ]
                            parent_update = {
                                "quote_breakdown": _bd,
                                "messages": updated_msgs,
                                "status": QuoteStatus.VALIDATED,
                            }
                            if resumen_gen:
                                parent_update["pdf_url"] = resumen_gen.get("pdf_url")
                                parent_update["excel_url"] = resumen_gen.get("excel_url")
                                parent_update["drive_url"] = resumen_gen.get("drive_url")

                            await db.execute(
                                update(Quote).where(Quote.id == quote_id).values(**parent_update)
                            )
                            await db.commit()
                        except Exception as e:
                            logging.error(f"Failed to save edificio Paso 3: {e}", exc_info=True)

                        yield {"type": "text", "content": paso3_response}
                        yield {"type": "done", "content": ""}
                        return  # ← EXIT: edificio Paso 3 done
                    else:
                        yield {"type": "text", "content": f"Error al generar documentos: {doc_result.get('error', 'desconocido')}"}
                        yield {"type": "done", "content": ""}
                        return

                # ── PASO 2: Pricing ──
                if _building_step == "step1_review" and _is_confirmation:
                    from app.modules.quote_engine.edificio_parser import render_edificio_paso2
                    yield {"type": "action", "content": "Calculando precios por material..."}

                    edif_summary = _bd["summary"]
                    edif_localidad = _p2quote.localidad or "Rosario"

                    paso2_data = render_edificio_paso2(edif_summary, edif_localidad)
                    paso2_response = paso2_data["rendered"] + "\n¿Confirmás para generar los presupuestos?"

                    # Save calc results + advance state machine
                    try:
                        _bd["building_step"] = "step2_quote"  # Next confirmation → Paso 3 (generate)
                        _bd["paso2_calc"] = {
                            "calc_results": paso2_data["calc_results"],
                            "mo_items": paso2_data["mo_items"],
                            "mo_total": paso2_data["mo_total"],
                            "grand_total_ars": paso2_data["grand_total_ars"],
                            "grand_total_usd": paso2_data["grand_total_usd"],
                        }
                        updated_msgs = list(_p2quote.messages or []) + [
                            {"role": "user", "content": [{"type": "text", "text": user_message}]},
                            {"role": "assistant", "content": [{"type": "text", "text": paso2_response}]},
                        ]
                        await db.execute(
                            update(Quote).where(Quote.id == quote_id).values(
                                quote_breakdown=_bd,
                                messages=updated_msgs,
                                total_ars=paso2_data["grand_total_ars"],
                                total_usd=paso2_data["grand_total_usd"],
                            )
                        )
                        await db.commit()

                        # ── Create building_child_material quotes ──
                        from app.modules.quote_engine.edificio_parser import build_edificio_doc_context
                        import uuid as _uuid_mod
                        child_contexts = build_edificio_doc_context(
                            edif_summary, _bd["paso2_calc"],
                            _p2quote.client_name or "", _p2quote.project or "",
                        )
                        child_ids = []
                        for ctx in child_contexts:
                            child_id = str(_uuid_mod.uuid4())
                            mat_raw = ctx.get("_mat_name_raw", "")
                            child_quote = Quote(
                                id=child_id,
                                quote_kind="building_child_material",
                                parent_quote_id=quote_id,
                                client_name=_p2quote.client_name,
                                project=_p2quote.project or f"Proyecto Edificio {_p2quote.client_name or ''}".strip(),
                                material=ctx.get("material_name", mat_raw),
                                localidad=_p2quote.localidad,
                                is_building=True,
                                status=QuoteStatus.DRAFT,
                                source=_p2quote.source,
                                is_read=True,
                                total_ars=ctx.get("total_ars", 0),
                                total_usd=ctx.get("total_usd", 0),
                                quote_breakdown={
                                    k: v for k, v in ctx.items()
                                    if not k.startswith("_")
                                },
                            )
                            db.add(child_quote)
                            child_ids.append(child_id)
                            logging.info(f"[edificio] Created child {child_id} for {mat_raw}")
                        await db.commit()
                        logging.info(f"[edificio] Created {len(child_ids)} children for parent {quote_id}")

                    except Exception as e:
                        logging.error(f"Failed to save edificio Paso 2: {e}", exc_info=True)

                    yield {"type": "text", "content": paso2_response}
                    yield {"type": "done", "content": ""}
                    return  # ← EXIT: no Claude for edificio Paso 2
            except Exception as e:
                logging.warning(f"Edificio Paso 2 bypass failed, falling back to Claude: {e}")

        # Build user message content
        content = []
        pdf_has_images = False  # Track if PDF has drawings (needs vision pass)
        _expected_m2 = None  # Surface area from planilla (if found) for validation
        is_visual_building = False  # Track if this is a multipágina CAD building (Ventus-type)
        if plan_bytes and plan_filename:
            # Persist plan file to temp so read_plan tool can access it later
            save_plan_to_temp(plan_filename, plan_bytes)
            # PR #64 — hash estable del plano crudo (antes de cualquier
            # rasterización / JPEG re-encoding). Se pasa a _run_dual_read
            # para dedup entre turnos. Se computa una sola vez acá.
            import hashlib as _hashlib_main
            _raw_plan_hash = _hashlib_main.sha256(plan_bytes).hexdigest()[:16]
            from app.modules.quote_engine.vigia import plano_sin_leer
            _sin_leer = plano_sin_leer(plan_filename, plan_bytes, extra_files)
            from app.modules.quote_engine.varias_paginas import preparar as _preparar_hojas
            ext = Path(plan_filename).suffix.lower()
            if ext == ".pdf":
                # Pasada 1: Extract text/tables from PDF with pdfplumber (exact, no hallucination)
                extracted_text = ""
                tables_all = []  # Collect all tables for summary
                num_pages = 0
                try:
                    import pdfplumber
                    import io as _io
                    _planilla_data = None  # Will hold parsed planilla if detected
                    with pdfplumber.open(_io.BytesIO(plan_bytes)) as pdf:
                        num_pages = len(pdf.pages)
                        for i, page in enumerate(pdf.pages):
                            # Extract tables first (structured data)
                            tables = page.extract_tables()
                            tables_all.extend(tables)

                            # Try to detect planilla layout (table on right side)
                            if not _planilla_data and tables:
                                try:
                                    from app.modules.quote_engine.planilla_parser import parse_planilla_table, detect_table_x_from_words
                                    table_objects = page.find_tables()
                                    _planilla_data = parse_planilla_table(
                                        tables, page_width=page.width, page_height=page.height,
                                        table_bboxes=table_objects
                                    )
                                    if _planilla_data:
                                        # Use word positions for accurate table x (bbox is unreliable)
                                        _word_x = detect_table_x_from_words(page)
                                        if _word_x > 0:
                                            _planilla_data.table_x0 = _word_x
                                        logging.info(f"[planilla] Detected: material={_planilla_data.material}, "
                                                     f"m2={_planilla_data.m2}, table_x0={_planilla_data.table_x0:.0f}")
                                        if _planilla_data.m2:
                                            _expected_m2 = _planilla_data.m2
                                except Exception as e:
                                    logging.warning(f"[planilla] Detection failed: {e}")

                            if tables:
                                for t_idx, table in enumerate(tables):
                                    extracted_text += f"\n--- Tabla {t_idx+1} (página {i+1}) ---\n"
                                    for row in table:
                                        cells = [str(c).strip() if c else "" for c in row]
                                        extracted_text += " | ".join(cells) + "\n"
                            # Also extract plain text (headers, notes, etc.)
                            page_text = page.extract_text()
                            if page_text:
                                extracted_text += f"\n--- Texto página {i+1} ---\n{page_text}\n"

                            # ── Vision detection: 3-condition heuristic ──
                            # Condition 1: Raster images > 200x200px
                            for img in (page.images or []):
                                w = img.get("width", 0) or img.get("x1", 0) - img.get("x0", 0)
                                h = img.get("height", 0) or img.get("top", 0) - img.get("bottom", 0)
                                if abs(w) > 200 and abs(h) > 200:
                                    pdf_has_images = True
                                    logging.info(f"Vision trigger: raster image {abs(w)}x{abs(h)} on page {i+1}")

                            # Condition 2: High vector density (CAD/architectural drawings)
                            VECTOR_LINES_THRESHOLD = 20
                            VECTOR_RECTS_THRESHOLD = 10
                            VECTOR_CURVES_THRESHOLD = 20
                            n_lines = len(page.lines or [])
                            n_rects = len(page.rects or [])
                            n_curves = len(page.curves or [])
                            if n_lines > VECTOR_LINES_THRESHOLD or n_rects > VECTOR_RECTS_THRESHOLD or n_curves > VECTOR_CURVES_THRESHOLD:
                                pdf_has_images = True
                                logging.info(f"Vision trigger: vector density on page {i+1} (lines={n_lines}, rects={n_rects}, curves={n_curves})")

                    # Condition 3: Low useful text + domain context (plano/obra keywords)
                    if not pdf_has_images and num_pages > 0:
                        avg_chars = len(extracted_text.strip()) / num_pages
                        PLAN_KEYWORDS = {"plano", "lámina", "lamina", "cocina", "obra", "escala", "corte", "planta", "tipología", "tipologia", "desarrollo", "mesada"}
                        text_lower = extracted_text.lower()
                        has_plan_context = any(kw in text_lower for kw in PLAN_KEYWORDS)
                        if avg_chars < 200 and has_plan_context:
                            pdf_has_images = True
                            logging.info(f"Vision trigger: low text ({avg_chars:.0f} chars/page avg) + plan keywords detected")
                    if extracted_text.strip():
                        # ── Extract M2 from planilla text (deterministic surface validator) ──
                        _expected_m2 = None
                        import re as _re_m2
                        # Match patterns like "M2  2,50 m2", "M2: 2.50m2", "2,50 m2 - Con zócalos"
                        _m2_patterns = [
                            r'(?:M2|m2|SUPERFICIE|superficie)\s*[:\|]?\s*(\d+[.,]\d+)\s*m2',
                            r'(\d+[.,]\d+)\s*m2\s*[-–—]\s*[Cc]on\s+z[oó]calos',
                            r'(\d+[.,]\d+)\s*m2',
                        ]
                        for _pat in _m2_patterns:
                            _m2_match = _re_m2.search(_pat, extracted_text)
                            if _m2_match:
                                _expected_m2 = float(_m2_match.group(1).replace(",", "."))
                                logging.info(f"[m2-validator] Extracted expected M2 from planilla: {_expected_m2}")
                                break

                        # Check if this is an edificio — use deterministic parser
                        from app.modules.quote_engine.edificio_parser import (
                            detect_edificio, parse_edificio_tables,
                            normalize_edificio_data, compute_edificio_aggregates,
                            validate_edificio, render_edificio_paso1,
                        )
                        detection = detect_edificio(user_message, tables_all)

                        if detection["is_edificio"]:
                            # ── EDIFICIO DETECTED ──
                            detection_mode = detection.get("detection_mode", "keyword")
                            logging.info(f"Edificio detected (confidence={detection['confidence']:.2f}, mode={detection_mode}): {detection['reasons']}")

                            # Try tabular path first
                            raw_data = parse_edificio_tables(tables_all)
                            has_tabular_data = bool(raw_data.get("sections"))

                            if has_tabular_data:
                                # ── PATH A: TABULAR EDIFICIO (existing, 100% server-side) ──
                                detection_mode = "tabular"
                                norm_data = normalize_edificio_data(raw_data)
                                edif_summary = compute_edificio_aggregates(norm_data)
                                edif_validation = validate_edificio(norm_data, edif_summary)
                                rendered_paso1 = render_edificio_paso1(norm_data, edif_summary)

                                logging.info(f"Edificio tabular path: {edif_summary.get('totals', {})}")
                                if not edif_validation["is_valid"]:
                                    logging.error(f"Edificio validation FAILED: {edif_validation['errors']}")

                                paso1_response = rendered_paso1 + "\n\n¿Confirmás las piezas y medidas?"
                                all_warns = edif_validation.get("warnings", [])
                                errors = edif_validation.get("errors", [])
                                if errors:
                                    err_list = "\n".join(f"❌ {e}" for e in errors)
                                    paso1_response = rendered_paso1 + f"\n\n**Errores a corregir:**\n{err_list}\n\n⛔ Corregir antes de confirmar."
                                elif all_warns:
                                    ubic_warns = [w for w in all_warns if "sin ubicación" in w.lower()]
                                    m2_warns = [w for w in all_warns if "m2" in w.lower() or "m²" in w.lower()]
                                    qty_warns = [w for w in all_warns if "cantidad" in w.lower()]
                                    other_warns = [w for w in all_warns if w not in ubic_warns + m2_warns + qty_warns]
                                    parts = []
                                    if ubic_warns:
                                        parts.append(f"{len(ubic_warns)} piezas sin ubicación en planilla")
                                    if m2_warns:
                                        parts.append(f"{len(m2_warns)} diferencias de m² entre planilla y cálculo")
                                    if qty_warns:
                                        parts.append(f"{len(qty_warns)} piezas con cantidad > 1")
                                    for w in other_warns:
                                        parts.append(w)
                                    summary_text = " · ".join(parts) if parts else f"{len(all_warns)} advertencias"
                                    paso1_response = rendered_paso1 + f"\n\n*Advertencias no bloqueantes ({len(all_warns)}): {summary_text}.*\n\n¿Confirmás las piezas y medidas?"

                                import json as _json
                                pre_calc = {
                                    "building_step": "step1_review",
                                    "building_detection_mode": detection_mode,
                                    "summary": edif_summary,
                                    "validation": dict(edif_validation),
                                    "normalized_pieces": [dict(p) for s in norm_data.get("sections", []) for p in s.get("pieces", [])],
                                }

                            elif pdf_has_images:
                                # ── PATH B: VISUAL CAD EDIFICIO (new, uses Claude vision) ──
                                detection_mode = "visual_auto" if detection_mode != "manual_override" else "manual_override"
                                logging.info(f"Edificio visual CAD path (mode={detection_mode}): no tabular data, PDF has images")
                                from app.modules.quote_engine.visual_edificio_parser import (
                                    extract_visual_edificio, build_normalized_from_visual,
                                    render_visual_edificio_paso1, render_visual_edificio_choices,
                                )

                                yield {"type": "text", "content": "Analizando planos CAD con visión artificial... (puede tomar 15-30 segundos)"}

                                pages_data = await extract_visual_edificio(self.client, plan_bytes)

                                if not pages_data:
                                    yield {"type": "text", "content": "No se pudieron extraer datos del PDF. ¿Podés enviar la planilla con las medidas?"}
                                    yield {"type": "done", "content": ""}
                                    return

                                norm_data, visual_warnings, visual_blockers = build_normalized_from_visual(pages_data)

                                import json as _json
                                if visual_blockers:
                                    # Blockers (material ambiguo / failed pages) → stop and ask
                                    paso1_response = render_visual_edificio_choices(pages_data, visual_warnings, visual_blockers)

                                    # Track what the operator needs to resolve
                                    pending_actions = []
                                    if any("Material ambiguo" in b for b in visual_blockers):
                                        pending_actions.append("material_choice")
                                    if any("fallaron" in b for b in visual_blockers):
                                        pending_actions.append("failed_pages_confirmation")

                                    pre_calc = {
                                        "building_step": "awaiting_material_choice",
                                        "building_detection_mode": detection_mode,
                                        "visual_pages_raw": pages_data,
                                        "warnings": visual_warnings,
                                        "blockers": visual_blockers,
                                        "pending_actions": pending_actions,
                                        "source": "visual_cad",
                                    }
                                else:
                                    # No blockers → proceed to Paso 1 review
                                    edif_summary = compute_edificio_aggregates(norm_data)
                                    edif_validation = validate_edificio(norm_data, edif_summary)
                                    paso1_response = render_visual_edificio_paso1(
                                        pages_data, norm_data, edif_summary, visual_warnings,
                                    )
                                    paso1_response += "\n\n¿Confirmás las piezas y medidas?"

                                    pre_calc = {
                                        "building_step": "step1_review",
                                        "building_detection_mode": detection_mode,
                                        "summary": edif_summary,
                                        "validation": dict(edif_validation),
                                        "normalized_pieces_flat": [dict(p) for s in norm_data.get("sections", []) for p in s.get("pieces", [])],
                                        "visual_pages_raw": pages_data,
                                        "warnings": visual_warnings,
                                        "source": "visual_cad",
                                    }
                            else:
                                # No tables, no images — ask for planilla
                                yield {"type": "text", "content": "Detecté que es un edificio, pero el PDF no tiene tablas ni planos visibles. ¿Podés enviar la planilla con las medidas en formato tabla (Excel o CSV)?"}
                                yield {"type": "done", "content": ""}
                                return

                            # ── Common save & emit for both tabular and visual paths ──
                            try:
                                # Extract client/project from message if quote doesn't have them yet
                                _update_vals = {
                                    "is_building": True,
                                    "quote_kind": "building_parent",
                                    "quote_breakdown": pre_calc,
                                }
                                _cur_q = await db.execute(select(Quote).where(Quote.id == quote_id))
                                _cur_quote = _cur_q.scalar_one_or_none()
                                if _cur_quote:
                                    extracted = _extract_quote_info(user_message)
                                    if not (_cur_quote.client_name or "").strip() and extracted.get("client_name"):
                                        _update_vals["client_name"] = extracted["client_name"]
                                    if not (_cur_quote.project or "").strip() and extracted.get("project"):
                                        _update_vals["project"] = extracted["project"]

                                await db.execute(
                                    update(Quote).where(Quote.id == quote_id).values(**_update_vals)
                                )
                                await db.commit()
                            except Exception as e:
                                logging.error(f"Failed to save edificio pre-calc: {e}")

                            clean_user_content = [{"type": "text", "text": user_message}]
                            if plan_bytes:
                                clean_user_content.insert(0, {"type": "text", "text": "(adjunto planos edificio)"})
                            assistant_msg = {"role": "assistant", "content": [{"type": "text", "text": paso1_response}]}
                            try:
                                updated_messages = list(messages) + [
                                    {"role": "user", "content": clean_user_content},
                                    assistant_msg,
                                ]
                                await db.execute(
                                    update(Quote).where(Quote.id == quote_id).values(messages=updated_messages)
                                )
                                await db.commit()
                            except Exception as e:
                                logging.error(f"Failed to save edificio conversation: {e}")

                            yield {"type": "text", "content": paso1_response}
                            yield {"type": "done", "content": ""}
                            return  # ← EXIT: no Claude loop for edificio Paso 1
                        else:
                            # Non-edificio PDF
                            if _planilla_data:
                                # Planilla detected — send structured context instead of raw table
                                from app.modules.quote_engine.planilla_parser import build_planilla_context
                                planilla_ctx = build_planilla_context(_planilla_data)
                                content.append({"type": "text", "text": planilla_ctx})
                                logging.info(f"[planilla] Sending structured context ({len(planilla_ctx)} chars) instead of raw table")
                            else:
                                # Regular PDF — send extracted text with safety instructions
                                content.append({"type": "text", "text": f"[TEXTO EXTRAÍDO DEL PDF — DATOS EXACTOS]\n⛔ Extraído con precisión 100%. USAR TAL CUAL. Celda \"-\" o vacía = NO APLICA. NUNCA inferir ni inventar.\n\n{extracted_text.strip()}"})

                        logging.info(f"Extracted {len(extracted_text)} chars of text from PDF ({len(plan_bytes)} bytes)")
                except Exception as e:
                    logging.warning(f"pdfplumber extraction failed: {e}")

                # Pasada 2: If PDF has drawings/images, also send as document for vision
                if pdf_has_images or not extracted_text.strip():
                    if _planilla_data and _planilla_data.table_x0 > 0:
                        # Planilla: send ONLY the drawing (left side), not the full PDF
                        try:
                            from pdf2image import convert_from_bytes as _cfb
                            from app.modules.quote_engine.planilla_parser import crop_drawing_from_page
                            from app.modules.quote_engine.plan_raster import dpi_para_pdf as _dpi_pdf
                            _plan_dpi = _dpi_pdf(plan_bytes, (ai_cfg if 'ai_cfg' in dir() else get_ai_config()).get("plan_rasterization_dpi", 300))
                            _raster_pages = _cfb(plan_bytes, dpi=_plan_dpi, first_page=1, last_page=1)
                            if _raster_pages:
                                _drawing_img = crop_drawing_from_page(_raster_pages[0], _planilla_data, dpi=_plan_dpi)
                                # Convert to JPEG bytes
                                _draw_buf = _io.BytesIO()
                                _drawing_img.save(_draw_buf, format="JPEG", quality=85)
                                _draw_bytes = _draw_buf.getvalue()
                                content.append({
                                    "type": "image",
                                    "source": {
                                        "type": "base64",
                                        "media_type": "image/jpeg",
                                        "data": base64.b64encode(_draw_bytes).decode(),
                                    },
                                })
                                logging.info(f"[planilla] Sending cropped drawing only ({_drawing_img.width}x{_drawing_img.height}, {len(_draw_bytes)} bytes)")

                                # ── COTAS + SPECS: extract dimensional text + leyenda from PDF ──
                                _cotas_text = None
                                try:
                                    from app.modules.quote_engine.cotas_extractor import (
                                        extract_cotas_from_drawing,
                                        extract_specs_from_table,
                                        format_cotas_and_specs,
                                    )
                                    _cotas = extract_cotas_from_drawing(
                                        page,
                                        table_x0=_planilla_data.table_x0,
                                        dpi=_plan_dpi,
                                    )
                                    _specs = extract_specs_from_table(
                                        page,
                                        table_x0=_planilla_data.table_x0,
                                    )
                                    if _cotas or _specs:
                                        _cotas_text = format_cotas_and_specs(_cotas, _specs)
                                        logging.info(
                                            f"[cotas+specs] Injecting {len(_cotas)} cotas + "
                                            f"{len(_specs)} specs into dual read"
                                        )
                                    else:
                                        logging.info("[cotas+specs] Nothing extractable from PDF text → fallback to vision-only")
                                except Exception as e:
                                    logging.warning(f"[cotas+specs] Extraction failed, falling back to vision-only: {e}")

                                # ── DUAL READ (planilla path) — via helper ──
                                # PR #62 — skip si este turno es la confirmación del
                                # card previo. Sin esto, el re-envío del plano en el
                                # turno de confirmación disparaba un segundo dual_read
                                # que pisaba el verified_context recién guardado.
                                if _just_confirmed_dual_read:
                                    logging.info(f"[dual-read] skip (confirmation turn) for {quote_id}")
                                    _handled = False
                                    _dr_chunks = []
                                else:
                                    _extracted_cota_values_pl = [c.value for c in _cotas] if _cotas else []
                                    yield {"type": "action", "content": "🔎 Reconociendo mesadas y cotas del plano..."}
                                    _handled, _dr_chunks = await _run_dual_read(
                                        db,
                                        quote_id,
                                        _draw_bytes,
                                        crop_label=_planilla_data.ubicacion or "cocina",
                                        planilla_m2=_planilla_data.m2,
                                        cotas_text=_cotas_text,
                                        extracted_cota_values=_extracted_cota_values_pl,
                                        extracted_cotas=list(_cotas or []),
                                        user_message=user_message,
                                        plan_filename=plan_filename,
                                        plan_hash=_raw_plan_hash,
                                        sin_leer=_sin_leer,
                                        otras_hojas=_preparar_hojas(plan_bytes, _plan_dpi),
                                    )
                                for _c in _dr_chunks:
                                    yield _c
                                if _handled:
                                    return

                        except Exception as e:
                            logging.warning(f"[planilla] Drawing crop failed, falling back to full PDF: {e}")
                            content.append({
                                "type": "document",
                                "source": {
                                    "type": "base64",
                                    "media_type": "application/pdf",
                                    "data": base64.b64encode(plan_bytes).decode(),
                                },
                            })
                    else:
                        content.append({
                            "type": "document",
                            "source": {
                                "type": "base64",
                                "media_type": "application/pdf",
                                "data": base64.b64encode(plan_bytes).decode(),
                            },
                        })
                        logging.info(f"PDF has images/drawings — sending as document for vision pass")

                    # Detect visual building: multipágina CAD with building keywords
                    # Search in: extracted text + filename + user message (operator often says "edificio X")
                    _building_keywords = ["tipolog", "cantidad", "unidad", "piso", "fideicomiso",
                                          "edificio", "obra", "cocina", "desarrollo", "lamina", "lámina",
                                          "departamento", "depto", "dpto", "ventus", "montevideo"]
                    _all_searchable = (extracted_text + " " + plan_filename + " " + user_message).lower()
                    _keyword_hits = sum(1 for kw in _building_keywords if kw in _all_searchable)
                    from app.modules.quote_engine.varias_paginas import parece_edificio
                    _obra_edificio = parece_edificio(extracted_text, plan_filename, user_message)
                    if num_pages >= 3 and pdf_has_images and _keyword_hits >= 2 and _obra_edificio:
                        is_visual_building = True
                        logging.info(f"Visual building detected: {num_pages} pages, {_keyword_hits} keyword hits in text+filename+message")
                    elif num_pages > _max_paginas() and pdf_has_images:
                        # 5+ pages with vector density = almost certainly a building project
                        is_visual_building = True
                        logging.info(f"Visual building detected by page count: {num_pages} pages (keywords={_keyword_hits})")

                    # PR #55 — DUAL READ para PDF sin planilla (single-cocina flow).
                    # Rasteriza página 1 a JPEG y corre dual_read. Skipea visual
                    # buildings (usan pipeline propio).
                    if pdf_has_images and not is_visual_building and not _just_confirmed_dual_read:
                        try:
                            from pdf2image import convert_from_bytes as _cfb_nopl
                            import io as _io_nopl
                            from app.modules.quote_engine.plan_raster import dpi_para_pdf as _dpi_pdf_nopl
                            _plan_dpi_nopl = _dpi_pdf_nopl(plan_bytes, get_ai_config().get("plan_rasterization_dpi", 200))
                            _pages_nopl = _cfb_nopl(plan_bytes, dpi=_plan_dpi_nopl, first_page=1, last_page=1)
                            if _pages_nopl:
                                _buf_nopl = _io_nopl.BytesIO()
                                _pages_nopl[0].save(_buf_nopl, format="JPEG", quality=85)
                                _draw_bytes_nopl = _buf_nopl.getvalue()
                                # Extraer cotas del text layer del PDF (single-cocina sin
                                # planilla). Antes solo se extraía en el path edificio;
                                # para una planta residencial simple el cotas_text quedaba
                                # None y el LLM trabajaba 100% desde la imagen → fuente
                                # principal de errores tipo "1.75 / 2.35 inventados".
                                _cotas_nopl_text = None
                                _cotas_nopl_values: list[float] = []
                                _notas_nopl: list[str] = []
                                _texto_nopl = ""
                                _pagina_nopl = None
                                try:
                                    import pdfplumber as _pp_nopl
                                    from app.modules.quote_engine.cotas_extractor import (
                                        extract_cotas_from_drawing,
                                        extract_specs_from_table,
                                        format_cotas_for_prompt,
                                    )
                                    with _pp_nopl.open(_io_nopl.BytesIO(plan_bytes)) as _pdf_nopl:
                                        if _pdf_nopl.pages:
                                            _page_nopl = _pdf_nopl.pages[0]
                                            _page_w = float(getattr(_page_nopl, "width", 0) or 1e9)
                                            _cotas_nopl = extract_cotas_from_drawing(
                                                _page_nopl,
                                                table_x0=_page_w,  # full width — no planilla
                                                dpi=_plan_dpi_nopl,
                                            )
                                            _notas_nopl = extract_specs_from_table(_page_nopl, table_x0=_page_w)
                                            from app.modules.quote_engine.notas_servicios import decodificar_cid as _cid_nopl
                                            _texto_nopl = _cid_nopl(_page_nopl.extract_text() or "")
                                            from app.modules.quote_engine import plano_ambientes
                                            if plano_ambientes.activo():
                                                try:
                                                    _pagina_nopl = plano_ambientes.leer_pagina(_page_nopl)
                                                except Exception:  # noqa: BLE001 — sin recuadros se lee como antes
                                                    logging.exception(f"[plano-ambientes] {quote_id}")
                                            if _cotas_nopl:
                                                _cotas_nopl_text = format_cotas_for_prompt(_cotas_nopl)
                                                _cotas_nopl_values = [c.value for c in _cotas_nopl]
                                                logging.info(
                                                    f"[cotas/single-cocina] extracted {len(_cotas_nopl)} cotas "
                                                    f"from text layer: {[c.value for c in _cotas_nopl][:20]}"
                                                )
                                except Exception as _e_cot:
                                    logging.warning(f"[cotas/single-cocina] extraction failed (non-fatal): {_e_cot}")
                                yield {"type": "action", "content": "🔎 Reconociendo mesadas y cotas del plano..."}
                                _handled_nopl, _chunks_nopl = await _run_dual_read(
                                    db,
                                    quote_id,
                                    _draw_bytes_nopl,
                                    crop_label="plano",
                                    planilla_m2=None,
                                    cotas_text=_cotas_nopl_text,
                                    extracted_cota_values=_cotas_nopl_values,
                                    extracted_cotas=list(_cotas_nopl or []) if '_cotas_nopl' in locals() else [],
                                    user_message=user_message,
                                    plan_filename=plan_filename,
                                    plan_hash=_raw_plan_hash,
                                    sin_leer=_sin_leer,
                                    plan_notas=_notas_nopl,
                                    plan_texto=_texto_nopl,
                                    plan_pagina=_pagina_nopl,
                                    otras_hojas=_preparar_hojas(plan_bytes, _plan_dpi_nopl),
                                )
                                for _cc in _chunks_nopl:
                                    yield _cc
                                if _handled_nopl:
                                    return
                        except Exception as _e_nopl:
                            logging.warning(f"[dual-read] PDF sin planilla: rasterize fallback failed: {_e_nopl}")
                            await _anotar_lectura_fallida(db, quote_id, [AVISO_PLANO_NO_LEIDO])
                else:
                    logging.info(f"PDF is text-only (no images) — skipping vision pass, using extracted text only")
            else:
                media_type = "image/jpeg" if ext in [".jpg", ".jpeg"] else "image/webp" if ext == ".webp" else "image/png"
                content.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64.b64encode(plan_bytes).decode(),
                    },
                })

                # PR #55 — DUAL READ para imagen suelta (PNG/JPG/WebP).
                # Convierte a JPEG si hace falta y corre dual_read.
                # PR #62 — skip si este turno es la confirmación del card previo.
                if _just_confirmed_dual_read:
                    logging.info(f"[dual-read] skip imagen (confirmation turn) for {quote_id}")
                else:
                    try:
                        from PIL import Image as _PILImg
                        import io as _io_img
                        _img = _PILImg.open(_io_img.BytesIO(plan_bytes))
                        if _img.mode != "RGB":
                            _img = _img.convert("RGB")
                        _buf_img = _io_img.BytesIO()
                        _img.save(_buf_img, format="JPEG", quality=85)
                        _draw_bytes_img = _buf_img.getvalue()
                        yield {"type": "action", "content": "🔎 Reconociendo mesadas y cotas del plano..."}
                        _handled_img, _chunks_img = await _run_dual_read(
                            db,
                            quote_id,
                            _draw_bytes_img,
                            crop_label="plano",
                            planilla_m2=None,
                            cotas_text=None,
                            user_message=user_message,
                            plan_filename=plan_filename,
                            plan_hash=_raw_plan_hash,
                            sin_leer=_sin_leer,
                        )
                        for _cc in _chunks_img:
                            yield _cc
                        if _handled_img:
                            return
                    except Exception as _e_img:
                        logging.warning(f"[dual-read] Imagen: conversión fallback failed: {_e_img}")
                        await _anotar_lectura_fallida(db, quote_id, [AVISO_PLANO_NO_LEIDO])
                # Also send a 90° rotated version to catch margin text (configurable)
                if get_ai_config().get("rotate_plan_images", True):
                    try:
                        from PIL import Image
                        import io
                        img = Image.open(io.BytesIO(plan_bytes))
                        rotated = img.rotate(90, expand=True)
                        buf = io.BytesIO()
                        rotated.save(buf, format="JPEG", quality=85)
                        content.append({"type": "text", "text": "El siguiente es el MISMO plano rotado 90° para facilitar la lectura del texto en los márgenes laterales. Leé el texto de esta versión rotada (material, zócalo, frentín, etc.):"})
                        content.append({
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": base64.b64encode(buf.getvalue()).decode(),
                            },
                        })
                        logging.info(f"Added 90° rotated version of plan for margin text reading")
                    except Exception as e:
                        logging.warning(f"Could not create rotated plan version: {e}")
        # Attach extra files (additional images sent by operator)
        # Each image gets a 90° rotated version to catch vertical cotas
        if extra_files:
            from PIL import Image
            import io
            for file_bytes, filename in extra_files:
                ext_f = Path(filename).suffix.lower()
                if ext_f == ".pdf":
                    content.append({
                        "type": "document",
                        "source": {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(file_bytes).decode()},
                    })
                else:
                    mt = "image/jpeg" if ext_f in [".jpg", ".jpeg"] else "image/webp" if ext_f == ".webp" else "image/png"
                    content.append({
                        "type": "image",
                        "source": {"type": "base64", "media_type": mt, "data": base64.b64encode(file_bytes).decode()},
                    })
                    # Add 90° rotated version for vertical cotas
                    try:
                        img = Image.open(io.BytesIO(file_bytes))
                        rotated = img.rotate(90, expand=True)
                        buf = io.BytesIO()
                        rotated.save(buf, format="JPEG", quality=85)
                        content.append({
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()},
                        })
                    except Exception:
                        pass
            content.append({"type": "text", "text": f"Las imágenes de arriba incluyen cada pieza en orientación original Y rotada 90°. Si una cota no se lee bien en una versión, leerla de la otra. Comparar ambas versiones para cada pieza."})
            logging.info(f"Attached {len(extra_files)} extra files + rotated versions to message")

        # Always include a text block — Anthropic rejects empty text content blocks
        text = user_message.strip() if user_message.strip() else "(adjunto plano)"
        content.append({"type": "text", "text": text})

        # Sanitize history — remove any empty text blocks from prior messages
        clean_messages = []
        for msg in messages:
            mc = msg.get("content", "")
            if isinstance(mc, list):
                filtered = [b for b in mc if not (isinstance(b, dict) and b.get("type") == "text" and not (b.get("text") or "").strip())]
                if filtered:
                    clean_messages.append({**msg, "content": filtered})
                else:
                    clean_messages.append({**msg, "content": [{"type": "text", "text": "."}]})
            elif isinstance(mc, str) and not mc.strip():
                clean_messages.append({**msg, "content": "."})
            else:
                clean_messages.append(msg)

        # PR #379 — `clean_user_content` es lo que persiste en DB como user
        # turn. Antes era `copy.deepcopy(content)` que arrastraba TODO lo
        # que va a Claude: el plan image binary, el bloque "[TEXTO
        # EXTRAÍDO DEL PDF — DATOS EXACTOS]..." con el dump completo del
        # PDF, y los bloques "[SISTEMA — ...]" que se inyectan más abajo.
        # Ese payload no pertenece al historial de chat del operador — es
        # input interno para Claude. Al reabrir el quote se mostraba como
        # si el operador hubiera escrito todo eso.
        #
        # Ahora: el user turn en DB es SOLO el texto que escribió el
        # operador (o un placeholder "(adjuntó plano: X)" si subió un
        # plano sin texto). El content completo sigue yendo a Claude
        # intacto — esto afecta solo la persistencia.
        _text_for_db = (user_message or "").strip() or (
            f"(adjuntó plano: {plan_filename})" if plan_filename else "(adjunto plano)"
        )
        clean_user_content = [{"type": "text", "text": _text_for_db}]

        # Inject context hint based on quote state
        try:
            _ctx_q = await db.execute(select(Quote).where(Quote.id == quote_id))
            _ctx_quote = _ctx_q.scalar_one_or_none()
            if _ctx_quote and _ctx_quote.quote_breakdown:
                bd = _ctx_quote.quote_breakdown
                is_validated = _ctx_quote.pdf_url or _ctx_quote.status in (QuoteStatus.VALIDATED, QuoteStatus.SENT)
                if is_validated:
                    # Strict patch mode — only MO changes via patch_quote_mo
                    ctx_hint = (
                        f"\n[SISTEMA — MODO PATCH ACTIVO]\n"
                        f"Este presupuesto YA tiene documentos generados (material: {bd.get('material_name')}, "
                        f"total_ars: {bd.get('total_ars')}, total_usd: {bd.get('total_usd')}). "
                        f"Estás en MODO PATCH. Usá patch_quote_mo para cambios de MO (flete, colocación). "
                        f"NO volver a preguntar datos ni piezas. NO usar calculate_quote para cambios de MO."
                    )
                else:
                    # Draft with breakdown but no docs — free edit mode
                    ctx_hint = (
                        f"\n[SISTEMA — EDICIÓN LIBRE]\n"
                        f"Este presupuesto tiene un cálculo previo (material: {bd.get('material_name')}, "
                        f"total_ars: {bd.get('total_ars')}, total_usd: {bd.get('total_usd')}) pero AÚN NO tiene documentos generados.\n"
                        f"- Cambios de MO (flete, colocación) → usá patch_quote_mo\n"
                        f"- Cambios de material, piezas, medidas → usá calculate_quote (recálculo completo)\n"
                        f"NO volver a preguntar datos que ya tenés. Aplicar el cambio directo."
                    )
                if isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            block["text"] = block["text"] + ctx_hint
                            break
        except Exception:
            pass

        # Detect multiple materials in user message → inject hint
        _msg_lower = user_message.lower() if isinstance(user_message, str) else ""
        _multi_mat_patterns = [" y ", " o ", "opción 1", "opcion 1", "alternativa", "también en ", "tambien en "]
        _material_keywords = ["silestone", "dekton", "neolith", "puraprima", "purastone", "laminatto",
                              "granito", "mármol", "marmol", "negro brasil", "carrara"]
        _mat_count = sum(1 for mk in _material_keywords if mk in _msg_lower)
        if _mat_count >= 2 and any(p in _msg_lower for p in _multi_mat_patterns):
            multi_mat_hint = (
                "\n\n[SISTEMA — MÚLTIPLES MATERIALES DETECTADOS]\n"
                "El operador pidió presupuestar más de un material en este mensaje. "
                "Llamar calculate_quote UNA VEZ POR MATERIAL, con las mismas piezas y medidas para cada uno. "
                "Cada material genera un presupuesto independiente."
            )
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        block["text"] = block["text"] + multi_mat_hint
                        break

        # If SINGLE plan attached, inject instruction to request separate images when multiple pieces detected
        # If multiple files attached (2+), they ARE the separate captures — process them directly
        total_files = 1 + len(extra_files or []) if has_plan else 0
        if has_plan and total_files == 1:
            multi_hint = "\n\n[SISTEMA — INSTRUCCIÓN OBLIGATORIA SOBRE PLANOS]\n⛔ ANTES de leer medidas, contá cuántas piezas hay en cuadros/boxes separados.\n⛔ Si hay 3 o más piezas en cuadros separados: PARAR. NO leer medidas. Pedir al operador capturas individuales de cada cuadro.\n⛔ Decir EXACTAMENTE: 'Veo [N] piezas en cuadros separados. Para leer bien las medidas, necesito que me mandes una captura de cada cuadro por separado.'\n⛔ NO usar read_plan, NO intentar leer del plano general, NO calcular. Solo pedir las capturas y esperar.\n⛔ Si son 1-2 piezas, podés leerlas directo."
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        block["text"] = block["text"] + multi_hint
                        break
        elif has_plan and total_files > 1:
            multi_read_hint = f"\n\n[SISTEMA — CAPTURAS INDIVIDUALES RECIBIDAS]\nEl operador mandó {total_files} imágenes separadas. Cada imagen es UNA pieza/cuadro individual. Leé las medidas de CADA imagen por separado. Compará la versión original y la rotada para cada pieza. NO pidas más capturas — ya las tenés todas."
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        block["text"] = block["text"] + multi_read_hint
                        break

        # Append user message to history (injected for Claude, clean for DB)
        # System triggers are internal — don't pass them to Claude or save as user message
        _is_system_trigger = user_message.startswith("[SYSTEM_TRIGGER:")

        # Nota: [DUAL_READ_CONFIRMED] ya fue manejado al inicio de stream_chat
        # (reasigna user_message antes de construir content). Si por algún
        # motivo el prefijo llegó hasta acá, Claude lo procesa tal cual.

        if _is_system_trigger:
            new_messages = clean_messages  # No user message for Claude
            db_messages = clean_messages   # No user message in DB
            logging.info(f"[system-trigger] {user_message} — not added to message history")
        else:
            new_messages = clean_messages + [{"role": "user", "content": content}]
            db_messages = clean_messages + [{"role": "user", "content": clean_user_content}]

        # Agentic loop with tool use
        assistant_messages = []
        # OPT-05: Per-quote cost tracking
        _total_input_tokens = 0
        _total_output_tokens = 0
        _total_cache_read = 0
        _total_cache_write = 0
        _total_cost_usd = 0.0
        _modelos_usados: set[str] = set()
        _loop_iterations = 0
        # Notify operator about processing mode
        # Detect edificio for action message
        _is_edificio_mode = False
        if has_plan and not pdf_has_images:
            # Check if edificio was detected
            try:
                from app.modules.quote_engine.edificio_parser import detect_edificio as _det
                _det_result = _det(user_message, tables_all if 'tables_all' in dir() else [])
                _is_edificio_mode = _det_result.get("is_edificio", False)
            except Exception:
                pass
            if _is_edificio_mode:
                yield {"type": "action", "content": "🏗️ Modo edificio — datos extraídos y calculados por el sistema"}
            else:
                yield {"type": "action", "content": "📄 Modo texto — planilla detectada, extracción exacta (sin Opus)"}
        elif has_plan and pdf_has_images:
            yield {"type": "action", "content": "📐 Modo plano — dibujo detectado, usando Opus para lectura visual"}
        else:
            yield {"type": "action", "content": "Leyendo catálogos y calculando..."}

        _list_pieces_called = False  # Track if list_pieces was called (guardrail for Paso 1)
        _list_pieces_retry_done = False  # Prevent infinite retry
        _last_had_visual_tool = False  # Track if previous iteration used a visual tool (read_plan)
        _suppress_text = False        # Suppress streaming text during visual tool loops
        _read_plan_calls = 0          # Count read_plan calls to enforce limit
        MAX_READ_PLAN_CALLS = 3       # Hard limit: max 3 read_plan calls per conversation
        _visual_builder_done = False  # Track if visual builder already processed

        # PR #423 — retry counter (Issue #422). Caso DYSCON observado en
        # producción: cuando una tool retorna error, Sonnet a veces intenta
        # auto-fixear inventando valores (en el caso real, infló m² 1755%).
        # Guardrail-B atrapó ESE caso específico, pero el patrón vuelve con
        # cualquier validator nuevo que metamos. Lógica aislada en
        # `retry_guard` para que sea unit-testable sin mockear Anthropic.
        # Reset implícito: cada llamada nueva a `stream_chat` (turno del
        # operador) crea un dict nuevo.
        from app.modules.agent.retry_guard import (
            build_retry_block_result,
            increment_failure,
            is_tool_failure,
            should_block_retry,
            DEFAULT_RETRY_THRESHOLD,
        )
        _tool_failure_count: dict[str, int] = {}

        # PR #441 (P3.1) — tracking de TODAS las tools llamadas en
        # este turno del operador (acumulado a través de las
        # iteraciones del while). Usado por el detector de
        # alucinaciones cuando el turno cierra: si Sonnet emitió
        # un claim de cambio ("cambié X", "modifiqué Y") sin haber
        # llamado ninguna mutation tool, log warning. Issue #422 +
        # caso DYSCON (29/04/2026 — "cambiá la demora" donde Sonnet
        # respondía "cambiado" sin tocar nada).
        _tools_called_this_turn: set[str] = set()

        while True:
            if _loop_iterations >= MAX_ITERATIONS:
                logging.error(f"Agent exceeded MAX_ITERATIONS ({MAX_ITERATIONS}) for quote {quote_id}")
                yield {"type": "action", "content": f"⚠️ Se alcanzó el límite de iteraciones ({MAX_ITERATIONS}). Intentá con un enunciado más simple."}
                break

            full_text = ""
            tool_uses = []

            # Model selection:
            # - Opus: first iteration with plan, OR iteration after visual tool call
            # - Sonnet: everything else (prices, MO, docs)
            ai_cfg = get_ai_config()
            OPUS_MODEL = ai_cfg.get("opus_vuelta0_model") or settings.OPUS_MODEL
            VISUAL_TOOLS = {"read_plan"}  # Tools that need visual context preserved
            needs_vision = has_plan and pdf_has_images

            # Show a brief status for visual PDF processing (operator sees blank otherwise)
            if needs_vision and pdf_has_images and _loop_iterations == 0:
                yield {"type": "action", "content": "📐 Analizando plano..."}
            # Use Opus on first iteration OR when previous iteration used a visual tool
            use_opus = _usar_opus(needs_vision, _loop_iterations, _last_had_visual_tool, _despiece_confirmado, ai_cfg)
            current_model = OPUS_MODEL if use_opus else settings.ANTHROPIC_MODEL
            if use_opus:
                logging.info(f"Using Opus for plan reading (iteration {_loop_iterations + 1}, visual_tool_prev={_last_had_visual_tool})")
            elif has_plan and _loop_iterations == 0 and not pdf_has_images:
                logging.info(f"PDF is text-only — using Sonnet (no Opus needed)")

            # Strip plan images from messages — BUT preserve if:
            # - previous iteration used a visual tool (read_plan)
            # - auto-advancing to next page (needs PDF for zone detection)
            _should_strip = _loop_iterations > 0 and has_plan and not _last_had_visual_tool and not _auto_advance_visual
            if _should_strip:
                msgs_for_api = []
                for msg in new_messages:
                    content = msg.get("content", "")
                    if isinstance(content, list):
                        filtered = [b for b in content if not (isinstance(b, dict) and b.get("type") in ("image", "document"))]
                        if not filtered:
                            filtered = [{"type": "text", "text": "(plano ya leído en iteración anterior)"}]
                        msgs_for_api.append({**msg, "content": filtered})
                    else:
                        msgs_for_api.append(msg)
                logging.info(f"Stripped visual content from messages (iteration {_loop_iterations + 1})")
            else:
                msgs_for_api = new_messages
                if _loop_iterations > 0 and _last_had_visual_tool:
                    logging.info(f"Preserving visual content (iteration {_loop_iterations + 1} — previous used visual tool)")

            # Retry loop for rate limit errors
            for attempt in range(MAX_RETRIES + 1):
                try:
                    # Edificio: remove list_pieces from available tools —
                    # data comes from deterministic pipeline, not list_pieces
                    active_tools = [t for t in TOOLS if t["name"] != "list_pieces"] if is_building else TOOLS

                    # Una pregunta del operador se responde; no se ejecuta (ver question_guard.py).
                    _is_question = is_pure_question(user_message)
                    if _is_question:
                        active_tools = [t for t in active_tools if t["name"] not in MUTATING_TOOLS]

                    # Visual building: remove read_plan on first iteration to force JSON extraction
                    # Claude must use native vision on the PDF document, not call read_plan
                    # read_plan comes back in later iterations if needed for corrections/zoom
                    if is_visual_building and not _visual_builder_done:
                        active_tools = [t for t in active_tools if t["name"] != "read_plan"]

                    # Dynamic max_tokens: higher for visual PDFs (7+ láminas need space for analysis + tool_use)
                    _max_tokens = 16384 if (needs_vision and pdf_has_images) else 8096

                    async with self.client.messages.stream(
                        model=current_model,
                        max_tokens=_max_tokens,
                        system=with_question_addendum(system_prompt) if _is_question else system_prompt,
                        messages=_con_cache_en_historial(msgs_for_api + _compact_tool_results(assistant_messages)),
                        tools=active_tools,
                    ) as stream:
                        async for event in stream:
                            if hasattr(event, "type"):
                                if event.type == "content_block_delta":
                                    if getattr(event.delta, "text", None):  # Opus 5.5 manda deltas con text=None
                                        full_text += event.delta.text
                                        # For visual PDFs: buffer ALL text until we know if this
                                        # iteration has tool calls. If it does, text is monologue
                                        # and gets suppressed. If not, it's the final response
                                        # and gets flushed in the no-tool-calls branch below.
                                        if not (needs_vision and pdf_has_images):
                                            yield {"type": "text", "content": event.delta.text}
                                        # For non-visual flows, stream text normally
                                elif event.type == "content_block_start":
                                    if hasattr(event.content_block, "type") and event.content_block.type == "tool_use":
                                        tool_uses.append({
                                            "id": event.content_block.id,
                                            "name": event.content_block.name,
                                            "input": {},
                                        })

                        final_message = await stream.get_final_message()

                    # Log and accumulate token usage
                    _loop_iterations += 1
                    if hasattr(final_message, "usage"):
                        usage = final_message.usage
                        cache_read = getattr(usage, "cache_read_input_tokens", 0)
                        cache_create = getattr(usage, "cache_creation_input_tokens", 0)
                        _total_input_tokens += usage.input_tokens
                        _total_output_tokens += usage.output_tokens
                        _total_cache_read += cache_read
                        _total_cache_write += cache_create
                        _total_cost_usd += _costo_usd_vuelta(
                            current_model, usage.input_tokens, usage.output_tokens, cache_read or 0, cache_create or 0)
                        _modelos_usados.add("opus" if "opus" in current_model else "sonnet")
                        logging.info(
                            f"Token usage [iter {_loop_iterations}] — input: {usage.input_tokens}, "
                            f"cache_read: {cache_read}, "
                            f"cache_create: {cache_create}, "
                            f"output: {usage.output_tokens}"
                        )

                    break  # Success — exit retry loop

                except anthropic.RateLimitError:
                    if attempt == MAX_RETRIES:
                        logging.error("Rate limit exceeded after all retries")
                        yield {"type": "error", "code": "rate_limit", "content": "Valentina está saturada. Probá de nuevo en un minuto."}
                        yield {"type": "done", "content": "", "error": True}
                        return
                    delay = RETRY_DELAYS[attempt]
                    logging.warning(f"Rate limit hit, retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                    yield {"type": "action", "content": f"⏳ Esperando disponibilidad... ({delay}s)"}
                    for _ in range(delay):
                        await asyncio.sleep(1)
                        yield {"type": "ping", "content": ""}

                except anthropic.APIStatusError as e:
                    is_overloaded = e.status_code == 529 or "overloaded" in str(e).lower()
                    if is_overloaded:
                        if attempt == MAX_RETRIES:
                            logging.error(f"API overloaded after all {MAX_RETRIES} retries for quote {quote_id}. Giving up.")
                            yield {"type": "error", "code": "overloaded", "content": "Valentina está saturada. Probá de nuevo en un minuto."}
                            yield {"type": "done", "content": "", "error": True}
                            return
                        delay = RETRY_DELAYS[attempt]
                        logging.warning(f"API overloaded, retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                        yield {"type": "action", "content": f"⏳ Servicio ocupado, reintentando... ({delay}s)"}
                        for _ in range(delay):
                            await asyncio.sleep(1)
                            yield {"type": "ping", "content": ""}
                    elif "usage limits" in str(e).lower() or "reached your specified" in str(e).lower():
                        logging.error(f"API usage limit reached: {e}")
                        yield {"type": "error", "code": "usage_limit", "content": "Se llegó al tope de uso del mes. Avisale a Javi."}
                        yield {"type": "done", "content": "", "error": True}
                        return
                    else:
                        logging.error(f"Anthropic API error: {e}")
                        yield {"type": "error", "code": "api_error", "content": "Valentina tuvo un problema. Probá de nuevo en unos segundos."}
                        yield {"type": "done", "content": "", "error": True}
                        return

            # ── Plan verification (skip — Opus reads the plan directly now) ──
            if False and has_plan and _loop_iterations == 1:
                try:
                    # Gather all text Valentina produced (from text blocks + tool inputs)
                    verify_text = full_text
                    # Also extract measurements from any tool call inputs (catalog_batch_lookup, calculate_quote)
                    for block in final_message.content:
                        if block.type == "tool_use" and block.input:
                            verify_text += f"\n{json.dumps(block.input, ensure_ascii=False)}"

                    if verify_text and len(verify_text) > 30:
                        from app.modules.agent.plan_verifier import verify_plan_reading
                        yield {"type": "action", "content": "Verificando lectura del plano..."}
                        corrections = await verify_plan_reading(plan_bytes, plan_filename, verify_text)
                        if corrections and corrections.get("discrepancias"):
                            # Discard Valentina's tool calls — she had wrong measurements
                            correction_text = "CORRECCIÓN DE MEDIDAS — un revisor encontró errores en tu lectura del plano:\n\n"
                            for d in corrections["discrepancias"]:
                                correction_text += f"- {d.get('pieza', '?')} {d.get('dimension', '?')}: leíste {d.get('valor_valentina')}, pero el plano dice {d.get('valor_plano')}. {d.get('correccion', '')}\n"
                            if corrections.get("medidas_correctas"):
                                correction_text += f"\nMedidas correctas verificadas: {json.dumps(corrections['medidas_correctas'], ensure_ascii=False)}"
                            correction_text += "\n\nCORREGÍ tus medidas con estos valores y recalculá todo desde cero. Usá SOLO las medidas del revisor."
                            # Add Valentina's response + correction as new messages
                            assistant_messages.append({"role": "assistant", "content": _serialize_content(final_message.content)})
                            # If there were tool calls, add fake results so message history is valid
                            tool_use_blocks_verify = [b for b in final_message.content if b.type == "tool_use"]
                            if tool_use_blocks_verify:
                                fake_results = [{"type": "tool_result", "tool_use_id": b.id, "content": '{"ok": false, "error": "Medidas incorrectas — revisor corrigió, recalcular"}'} for b in tool_use_blocks_verify]
                                assistant_messages.append({"role": "user", "content": fake_results})
                            assistant_messages.append({"role": "user", "content": [{"type": "text", "text": correction_text}]})
                            yield {"type": "text", "content": "\n\n_Corrección de medidas aplicada por el revisor._\n"}
                            logging.info(f"[plan-verifier] Injected {len(corrections['discrepancias'])} corrections for {quote_id}")
                            await asyncio.sleep(0.1)
                            continue  # Restart loop — Valentina recalculates with correct measurements
                        else:
                            logging.info(f"[plan-verifier] No discrepancies found for {quote_id}")
                except Exception as e:
                    logging.warning(f"[plan-verifier] Verification skipped: {e}")

            # ── Handle max_tokens truncation ──
            # If response was cut off by token limit, the agent may have been mid-analysis
            # or about to emit a tool_use. Continue the loop so Claude can finish.
            if getattr(final_message, "stop_reason", None) == "max_tokens":
                logging.warning(f"[max_tokens] Response truncated at iteration {_loop_iterations} — continuing loop")
                assistant_messages.append({"role": "assistant", "content": _serialize_content(final_message.content)})
                assistant_messages.append({"role": "user", "content": [{"type": "text", "text": (
                    "[SISTEMA] Tu respuesta se cortó por límite de tokens. "
                    "Continuá EXACTAMENTE donde quedaste. NO repitas lo que ya dijiste. "
                    "Si ibas a ejecutar una herramienta, ejecutala ahora."
                )}]})
                await asyncio.sleep(0.1)
                continue

            # Check if we need to handle tool calls
            tool_use_blocks = [b for b in final_message.content if b.type == "tool_use"]

            if not tool_use_blocks:
                # No tool calls — this is the final response.

                # PR #441 (P3.1) — detector de alucinaciones. Si
                # Sonnet emitió un claim de cambio ("cambié",
                # "modifiqué") en el texto pero NO llamó ninguna
                # mutation tool en todo el turno, log warning. NO
                # bloquea el turno (el operador igual ve la
                # respuesta) — solo observabilidad para diagnosticar
                # frecuencia. Si pasa seguido en prod, P3.2 escala
                # a notificación visible en la UI.
                try:
                    from app.modules.agent.hallucination_detector import (
                        detect_unsupported_change_claim,
                    )
                    _hd_warn = detect_unsupported_change_claim(
                        full_text or "",
                        _tools_called_this_turn,
                    )
                    if _hd_warn:
                        logging.warning(
                            f"[hallucination-detector:{quote_id}] {_hd_warn} "
                            f"text_preview={(full_text or '')[:200]!r}"
                        )
                except Exception as _e_hd:
                    # Detector nunca rompe el flow — solo observabilidad.
                    logging.debug(
                        f"[hallucination-detector:{quote_id}] "
                        f"check failed: {_e_hd}"
                    )

                # ── Visual building pipeline: page-by-page zone detection + extraction ──
                # Only for multipágina CAD buildings (Ventus-type), NOT simple images
                if is_visual_building and full_text and not _visual_builder_done:
                    from app.modules.quote_engine.visual_quote_builder import (
                        parse_visual_extraction,
                        parse_zone_detection,
                        auto_select_zone,
                        parse_page_confirmation,
                        resolve_visual_materials,
                        validate_visual_extraction,
                        compute_visual_geometry,
                        compute_field_confidence,
                        infer_visual_services,
                        build_visual_pending_questions,
                        get_tipologias_needing_second_pass,
                        merge_second_pass,
                        parse_focused_response,
                        render_page_confirmation,
                        render_final_paso1,
                        MaterialResolution,
                        TipologiaGeometry,
                    )
                    from app.modules.agent.tools.plan_tool import read_plan as _read_plan_fn
                    import copy as _copy

                    # Load or init page-by-page state from quote_breakdown
                    try:
                        _qr = await db.execute(select(Quote).where(Quote.id == quote_id))
                        _qt = _qr.scalar_one_or_none()
                        _bd = (_qt.quote_breakdown if _qt and _qt.quote_breakdown else {}) or {}
                    except Exception:
                        _bd = {}

                    _step = _bd.get("building_step", "")
                    _current_page = _bd.get("current_page", 1)
                    _total_pages = _bd.get("total_pages", num_pages if 'num_pages' in dir() else 1)
                    _page_data = _bd.get("page_data", {})
                    _zone_default = _bd.get("zone_default")
                    _pages_completed = _bd.get("pages_completed", [])

                    # ── Init on first entry ──
                    if not _step or _step in ("awaiting_visual_confirmation", "visual_step1_shown"):
                        # First time or re-entry: detect material + init state
                        # Try to get material from the first extraction
                        _mat_text = ""
                        _parsed_init = parse_visual_extraction(full_text)
                        if _parsed_init:
                            _mat_text = _parsed_init.get("material_text", "")
                        mat_res = resolve_visual_materials(_mat_text)
                        _bd["material_resolution"] = mat_res.to_dict()
                        _bd["total_pages"] = _total_pages
                        _bd["current_page"] = 1
                        _bd["page_data"] = {}
                        _bd["pages_completed"] = []
                        _bd["pdf_filename"] = plan_filename if plan_filename else ""
                        _current_page = 1
                        _page_data = {}
                        _pages_completed = []
                        _step = f"visual_page_{_current_page}"
                        _bd["building_step"] = _step
                        logging.info(f"[visual-pages] Init: {_total_pages} pages, material={mat_res.mode} → {mat_res.resolved}")

                    # ── Process current page state ──
                    _page_key = str(_current_page)
                    _pd = _page_data.get(_page_key, {})

                    # STEP 0A: Text extraction from full page (page 1 only)
                    # Extract material, artefactos, zócalos, quantity from the text panel
                    # This info is the same on all láminas — only need it once
                    if _current_page == 1 and "page_text_info" not in _bd:
                        try:
                            _text_crop = await _read_plan_fn(
                                _bd.get("pdf_filename", plan_filename or ""), [], page=1
                            )
                            _text_content = list(_text_crop) if isinstance(_text_crop, list) else []
                            _text_content.append({
                                "type": "text",
                                "text": (
                                    "Extraer SOLO datos de MARMOLERÍA de esta lámina. "
                                    "Responder SOLO JSON compacto con este schema exacto:\n"
                                    '{"material_text": "texto exacto de material y espesor de la sección MESADAS", '
                                    '"pileta_codes": ["sa-01", "sa-02"], '
                                    '"griferia_codes": ["gr-01"], '
                                    '"zocalo_height_cm": 7.5, '
                                    '"cantidad_unidades": 2, '
                                    '"notas": ["movemos pileta", "lateral con mármol?"]}\n'
                                    "Solo códigos de artefactos, NO descripciones largas. "
                                    "Ignorar: muebles, carpintería, herrería, instalaciones."
                                ),
                            })
                            _text_resp = await self.client.messages.create(
                                **params_de_llamada(settings.OPUS_MODEL, 500, temperatura_cero=False),  # Compact schema — only codes, no descriptions
                                system="Extraer información textual de una lámina de plano CAD. Solo JSON.",
                                messages=[{"role": "user", "content": _text_content}],
                            )
                            await registrar_uso(quote_id, settings.OPUS_MODEL, getattr(_text_resp, "usage", None), "agente_aux")
                            _text_raw = texto_de(_text_resp)
                            logging.info(f"[visual-pages] Page text extraction: {_text_raw[:300]}")

                            # Parse and persist — extract material_text even if JSON truncated
                            try:
                                _page_text_info = None
                                _text_json_match = re.search(r"```json\s*(.*?)```", _text_raw, re.DOTALL)
                                _raw_json_str = _text_json_match.group(1).strip() if _text_json_match else _text_raw
                                try:
                                    _page_text_info = json.loads(_raw_json_str)
                                except json.JSONDecodeError:
                                    # JSON truncated — try to find outermost object
                                    _text_brace_match = re.search(r"\{[\s\S]*\}", _raw_json_str)
                                    if _text_brace_match:
                                        try:
                                            _page_text_info = json.loads(_text_brace_match.group(0))
                                        except json.JSONDecodeError:
                                            pass

                                # Fallback: extract material_text by regex even from truncated JSON
                                _mat_text_extracted = None
                                if _page_text_info and _page_text_info.get("material_text"):
                                    _mat_text_extracted = _page_text_info["material_text"]
                                elif not _page_text_info:
                                    _mat_match = re.search(r'"material_text"\s*:\s*"([^"]+)"', _text_raw)
                                    if _mat_match:
                                        _mat_text_extracted = _mat_match.group(1)
                                        _page_text_info = {"material_text": _mat_text_extracted}
                                        logging.info(f"[visual-pages] Extracted material_text from truncated JSON: {_mat_text_extracted}")

                                if _page_text_info:
                                    _bd["page_text_info"] = _page_text_info
                                    # Use material_text for resolution if not already set
                                    if _mat_text_extracted and not _bd.get("material_resolution"):
                                        mat_res = resolve_visual_materials(_page_text_info["material_text"])
                                        _bd["material_resolution"] = mat_res.to_dict()
                                        logging.info(f"[visual-pages] Material from text panel: {mat_res.mode} → {mat_res.resolved}")
                            except (json.JSONDecodeError, Exception) as e:
                                logging.warning(f"[visual-pages] Text extraction parse failed: {e}")
                        except Exception as e:
                            logging.error(f"[visual-pages] Text extraction failed: {e}")

                    # STEP 0B: Zone detection (pasada 0) — separate Claude call
                    if _step == f"visual_page_{_current_page}" and "detected_zones" not in _pd:
                        # Get a crop of the full page for zone detection
                        from app.modules.agent.tools.plan_tool import read_plan as _read_plan_fn
                        _pdf_fn = _bd.get("pdf_filename", plan_filename or "")
                        try:
                            page_crop = await _read_plan_fn(_pdf_fn, [], page=_current_page)
                        except Exception as e:
                            logging.error(f"[visual-pages] Page {_current_page} crop failed: {e}")
                            page_crop = []

                        zone_content = list(page_crop) if isinstance(page_crop, list) else []
                        zone_content.append({
                            "type": "text",
                            "text": "Detectar todas las zonas nombradas de esta página. Solo JSON de zones.",
                        })

                        try:
                            zone_resp = await self.client.messages.create(
                                **params_de_llamada(settings.OPUS_MODEL, 1500, temperatura_cero=False),  # 500 was too low for 4-5 zones with bbox+view_type
                                system=(
                                    "Sos un detector de zonas de planos CAD. "
                                    "Detectar TODAS las zonas nombradas de esta página: PLANTA, CORTE 1-1, CORTE 2-2, DETALLE, etc. "
                                    "Para cada zona: name, bbox [x1,y1,x2,y2] en píxeles, view_type (top_view/section/detail/unknown), confidence (0-1). "
                                    "Si no tiene nombre → ZONA-N. "
                                    "Responder ÚNICAMENTE con JSON: {\"zones\": [...]}"
                                ),
                                messages=[{"role": "user", "content": zone_content}],
                            )
                            await registrar_uso(quote_id, settings.OPUS_MODEL, getattr(zone_resp, "usage", None), "agente_aux")
                            resp_text = texto_de(zone_resp)
                            logging.info(f"[visual-pages] Zone detection response: {resp_text[:200]}")
                            zones = parse_zone_detection(resp_text)
                        except Exception as e:
                            logging.error(f"[visual-pages] Zone detection call failed: {e}")
                            zones = []

                        if not zones:
                            zones = [{"name": "PÁGINA COMPLETA", "bbox": [0, 0, 700, 700], "view_type": "unknown", "confidence": 0.5}]
                        _pd["detected_zones"] = zones
                        _page_data[_page_key] = _pd
                        _bd["page_data"] = _page_data
                        logging.info(f"[visual-pages] Page {_current_page}: {len(zones)} zones detected")

                    # STEP B: Select zone (auto or operator rectangle)
                    if "detected_zones" in _pd and "selected_zone" not in _pd:
                        zones = _pd["detected_zones"]
                        _zone_default_bbox = _bd.get("zone_default_bbox")

                        # Fix G: Check if operator rectangle needed (page 1 only, ambiguous zones)
                        _needs_selector = (
                            _total_pages >= 2
                            and _current_page == 1
                            and len(zones) >= 2
                            and not any(z.get("view_type") == "top_view" and z.get("confidence", 0) >= 0.85 for z in zones)
                            and not _bd.get("zone_default")
                            and not _zone_default_bbox
                        )

                        if _needs_selector:
                            # Save page image for frontend
                            import base64 as _b64_mod
                            from app.core.static import OUTPUT_DIR
                            _img_saved = False
                            try:
                                _page_crop_for_selector = await _read_plan_fn(
                                    _bd.get("pdf_filename", plan_filename or ""), [], page=_current_page
                                )
                                for _block in (_page_crop_for_selector or []):
                                    if _block.get("type") == "image":
                                        _img_bytes = _b64_mod.b64decode(_block["source"]["data"])
                                        _img_dir = OUTPUT_DIR / quote_id
                                        _img_dir.mkdir(parents=True, exist_ok=True)
                                        _img_file = _img_dir / f"page_{_current_page}.jpg"
                                        _img_file.write_bytes(_img_bytes)
                                        _img_saved = True
                                        break
                            except Exception as e:
                                logging.error(f"[visual-pages] Failed to save page image: {e}")

                            if _img_saved:
                                _bd["building_step"] = f"visual_page_{_current_page}_zone_selector"
                                try:
                                    await db.execute(
                                        update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd)
                                    )
                                    await db.commit()
                                except Exception as e:
                                    logging.error(f"[visual-pages] Failed to persist zone_selector state: {e}")

                                yield {"type": "zone_selector", "content": json.dumps({
                                    "image_url": f"/files/{quote_id}/page_{_current_page}.jpg",
                                    "page_num": _current_page,
                                    "instruction": "Dibujá un rectángulo sobre la zona de la mesada de mármol",
                                })}
                                yield {"type": "done", "content": ""}
                                logging.info(f"[visual-pages] Page {_current_page}: showing zone selector to operator")
                                return
                            # If image save failed, fall through to auto-select

                        selected = auto_select_zone(zones, _zone_default, _zone_default_bbox)
                        if selected:
                            _pd["selected_zone"] = selected
                            _pd["zone_was_auto"] = True
                            _page_data[_page_key] = _pd
                            _bd["page_data"] = _page_data
                            logging.info(f"[visual-pages] Page {_current_page}: auto-selected zone '{selected['name']}'")

                    # STEP C: Extract tipología from zone crop
                    if "selected_zone" in _pd and "tipologias" not in _pd:
                        zone = _pd["selected_zone"]
                        bbox = zone.get("bbox", [0, 0, 700, 700])
                        logging.info(f"[visual-pages] Cropping zone '{zone['name']}' bbox={bbox} page={_current_page}")

                        # If bbox covers less than 30% of full page → use full page instead
                        bbox_area = abs(bbox[2] - bbox[0]) * abs(bbox[3] - bbox[1])
                        page_area = 700 * 700  # Approximate full page at 200 DPI
                        if bbox_area / max(page_area, 1) < 0.30:
                            logging.warning(f"[visual-pages] bbox covers only {bbox_area/page_area*100:.0f}% — using full page crop instead")
                            crop_instructions = []  # Empty = full page thumbnail
                        else:
                            crop_instructions = [{"label": zone["name"],
                                                  "x1": bbox[0], "y1": bbox[1],
                                                  "x2": bbox[2], "y2": bbox[3]}]

                        try:
                            crop_result = await _read_plan_fn(
                                _bd.get("pdf_filename", plan_filename or ""),
                                crop_instructions,
                                page=_current_page,
                            )
                        except Exception as e:
                            logging.error(f"[visual-pages] Crop failed page {_current_page}: {e}")
                            crop_result = []

                        # Claude extracts tipología from crop
                        if crop_result:
                            extraction_content = list(crop_result) if isinstance(crop_result, list) else []
                            extraction_content.append({
                                "type": "text",
                                "text": (
                                    f"Extraer tipología de esta zona (página {_current_page}). "
                                    f"Solo JSON con tipologias. No calcular m². "
                                    f"Filtrar SOLO sección MESADAS."
                                ),
                            })

                            # Load cotas guide from disk
                            _cotas_guide = ""
                            try:
                                _cotas_path = Path(__file__).parent.parent.parent.parent / "rules" / "plan-reading-cotas.md"
                                if _cotas_path.exists():
                                    _cotas_guide = _cotas_path.read_text(encoding="utf-8")
                                    logging.info(f"[visual-pages] Cotas guide loaded: True | length={len(_cotas_guide)}")
                                else:
                                    logging.warning(f"[visual-pages] Cotas guide NOT FOUND at {_cotas_path}")
                            except Exception as e:
                                logging.warning(f"[visual-pages] Cotas guide load error: {e}")

                            _extraction_system = (
                                "Estás analizando una vista cenital (desde arriba) de una cocina.\n"
                                "En esta vista las mesadas aparecen como rectángulos sombreados pegados a las paredes.\n"
                                "Vas a ver piletas (rectángulos con óvalo), anafes (círculos sobre mesada), y cotas numéricas.\n\n"
                                "FOCALIZATE ÚNICAMENTE en la geometría de la piedra (mesada):\n"
                                "- Medir los rectángulos sombreados que representan la mesada\n"
                                "- Leer cotas que estén sobre o junto a esos rectángulos\n"
                                "- Contar piletas y anafes que estén SOBRE la mesada\n\n"
                                "NO usar medidas de:\n"
                                "- Vistas de perfil lateral (cortes) — esas muestran el mueble, no la piedra desde arriba\n"
                                "- Objetos que no son piedra: heladera, microondas, lavarropas, horno\n"
                                "- Muebles bajo mesada (melamina/carpintería)\n"
                                "- Ancho total del ambiente\n\n"
                                "Si una medida no se puede leer con claridad → marcar como ambigua.\n\n"
                                "Responder ÚNICAMENTE con JSON usando EXACTAMENTE este schema:\n"
                                '{"material_text": "...", "tipologias": [{"id": "DC-02", "qty": 2, '
                                '"shape": "L", "depth_m": 0.62, "segments_m": [2.35, 1.15], '
                                '"backsplash_ml": 4.12, "embedded_sink_count": 1, "hob_count": 1, '
                                '"notes": [], "extraction_method": "direct_read", "page": 1}]}\n\n'
                                "Reglas de campos:\n"
                                "- shape: 'L' si tiene retorno con cota visible, 'linear' si es recta, 'U' si cubre 3 paredes, 'unknown' si ambiguo\n"
                                "- segments_m: en METROS (no cm). Para L: [tramo principal, retorno]. Para linear: [largo total]. "
                                "Para U: [tramo_izq, tramo_fondo_neto, tramo_der] — fondo ya con esquinas restadas\n"
                                "- depth_m: profundidad en METROS (no cm). Típico: 0.55-0.65\n"
                                "- embedded_sink_count: piletas empotradas por unidad (leer de simbología sa-01, etc)\n"
                                "- hob_count: anafes por unidad. Mesada continua + anafe empotrado = 1\n"
                                "- extraction_method: 'direct_read' si la cota es visible, 'inferred' si se dedujo\n"
                                "- NO calcular m² — el código lo hace\n\n"
                            )
                            if _cotas_guide:
                                _extraction_system += f"GUÍA COMPLETA DE LECTURA DE COTAS:\n{_cotas_guide}\n"

                            logging.info(f"[visual-pages] Crop content blocks: {len(extraction_content)}")
                            logging.info(f"[visual-pages] Extraction system prompt length: {len(_extraction_system)}")

                            try:
                                extraction_resp = await self.client.messages.create(
                                    **params_de_llamada(settings.OPUS_MODEL, 1000, temperatura_cero=False),
                                    system=_extraction_system,
                                    messages=[{"role": "user", "content": extraction_content}],
                                )
                                await registrar_uso(quote_id, settings.OPUS_MODEL, getattr(extraction_resp, "usage", None), "agente_aux")
                                resp_text = texto_de(extraction_resp)
                                logging.info(f"[visual-pages] Extraction response raw: {resp_text[:1000]}")
                                page_parsed = parse_visual_extraction(resp_text)
                                logging.info(f"[visual-pages] parse_visual_extraction result: {page_parsed is not None}, tipologias: {len(page_parsed.get('tipologias', [])) if page_parsed else 0}")
                            except Exception as e:
                                logging.error(f"[visual-pages] Extraction failed page {_current_page}: {e}")
                                page_parsed = None

                            if page_parsed and page_parsed.get("tipologias"):
                                tips = page_parsed["tipologias"]
                                # Compute confidence + Fix C second pass within zone bbox
                                for t in tips:
                                    conf = compute_field_confidence(t)
                                    t["_confidence"] = conf.to_dict()

                                # Second pass for doubtful tipologías (within same zone crop)
                                _field_confs = {t.get("id", ""): t.get("_confidence", {}) for t in tips}
                                ids_needing = get_tipologias_needing_second_pass(tips, _field_confs)
                                for tid in ids_needing[:3]:
                                    try:
                                        existing = _copy.deepcopy(next((t for t in tips if t.get("id") == tid), {}))
                                        existing.pop("_confidence", None)
                                        focused_resp = await self.client.messages.create(
                                            **params_de_llamada(settings.OPUS_MODEL, 300, temperatura_cero=False),
                                            system=(
                                                f"Verificar tipología {tid}. "
                                                f"Extracción anterior: {json.dumps(existing, ensure_ascii=False)}. "
                                                f"Corregir shape/segments_m/depth_m. Solo JSON."
                                            ),
                                            messages=[{"role": "user", "content": extraction_content}],
                                        )
                                        await registrar_uso(quote_id, settings.OPUS_MODEL, getattr(focused_resp, "usage", None), "agente_aux")
                                        sp_text = texto_de(focused_resp)
                                        sp_data = parse_focused_response(sp_text)
                                        if sp_data:
                                            tips = merge_second_pass(tips, sp_data, tid)
                                            logging.info(f"[visual-pages] Second pass {tid}: {sp_data.get('second_pass_notes', 'updated')}")
                                    except Exception as e:
                                        logging.error(f"[visual-pages] Second pass {tid} failed: {e}")

                                # Compute geometry for this page's tipologías
                                mat_res_dict = _bd.get("material_resolution", {})
                                mat_res = MaterialResolution(**mat_res_dict) if mat_res_dict else resolve_visual_materials("")
                                geo = compute_visual_geometry(tips, mat_res)

                                _pd["tipologias"] = tips
                                _pd["geometries"] = [
                                    {"id": g.id, "m2_unit": g.m2_unit, "m2_total": g.m2_total,
                                     "backsplash_ml_unit": g.backsplash_ml_unit,
                                     "backsplash_m2_total": g.backsplash_m2_total,
                                     "physical_pieces_total": g.physical_pieces_total}
                                    for g in geo.tipologias
                                ]
                            else:
                                # No tipologías extracted
                                # If using zone_default_bbox and it failed → retry or skip
                                _retries = _pd.get("zone_selector_retries", 0)
                                if _bd.get("zone_default_bbox") and _current_page > 1 and _retries < 2:
                                    logging.warning(f"[visual-pages] zone_default_bbox produced no tipologías on page {_current_page} (retry {_retries + 1}/2)")
                                    _pd["zone_default_failed"] = True
                                    _pd["zone_selector_retries"] = _retries + 1
                                    # Remove selected_zone to trigger re-selection with full page
                                    _pd.pop("selected_zone", None)
                                    _page_data[_page_key] = _pd
                                    _bd["page_data"] = _page_data
                                elif _bd.get("zone_default_bbox") and _current_page > 1 and _retries >= 2:
                                    logging.warning(f"[visual-pages] zone_default_bbox failed {_retries} times on page {_current_page} — auto-skipping")
                                    _pd["tipologias"] = []
                                    _pd["geometries"] = []
                                    _pd["confirmed"] = True
                                    _pd["skipped"] = True
                                    _page_data[_page_key] = _pd
                                    _bd["page_data"] = _page_data
                                else:
                                    _pd["tipologias"] = []
                                    _pd["geometries"] = []

                            _page_data[_page_key] = _pd
                            _bd["page_data"] = _page_data

                    # STEP D: Show page confirmation to operator
                    if "tipologias" in _pd and not _pd.get("confirmed"):
                        try:
                            tips = _pd.get("tipologias", [])
                            zone = _pd.get("selected_zone", {"name": "?"})
                            zone_auto = _pd.get("zone_was_auto", False)

                            # Build TipologiaGeometry objects for render
                            mat_res_dict = _bd.get("material_resolution", {})
                            try:
                                mat_res = MaterialResolution(**mat_res_dict) if mat_res_dict else resolve_visual_materials("")
                            except Exception as e:
                                logging.error(f"[visual-pages] MaterialResolution init failed: {e}, dict={mat_res_dict}")
                                mat_res = resolve_visual_materials("")
                            geo_full = compute_visual_geometry(tips, mat_res) if tips else None
                            geo_list = geo_full.tipologias if geo_full else []

                            confirmation_text = render_page_confirmation(
                                _current_page, _total_pages, zone, tips, geo_list, zone_auto
                            )
                            yield {"type": "text", "content": confirmation_text}
                        except Exception as e:
                            logging.error(f"[visual-pages] STEP D failed: {e}", exc_info=True)
                            yield {"type": "text", "content": f"Error procesando página {_current_page}: {str(e)}"}

                        _bd["building_step"] = f"visual_page_{_current_page}_confirm"
                        _bd["page_data"] = _page_data
                        try:
                            await db.execute(
                                update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd)
                            )
                            await db.commit()
                        except Exception as e:
                            logging.error(f"[visual-pages] Failed to persist page {_current_page}: {e}")

                        _visual_builder_done = True
                        assistant_messages.append({
                            "role": "assistant",
                            "content": _serialize_content(final_message.content),
                        })
                        break

                    # Shouldn't reach here — fallback
                    logging.warning(f"[visual-pages] Unexpected state: step={_step}, page={_current_page}")
                    yield {"type": "text", "content": full_text}

                elif needs_vision and pdf_has_images and full_text and not is_visual_building:
                    # Non-building visual PDF (simple plan, single page) — flush text
                    yield {"type": "text", "content": full_text}
                    logging.info(f"[visual-pdf] Flushed {len(full_text)} chars (non-building visual)")

                _suppress_text = False

                # ── Guardrail: Paso 1 must use list_pieces ──
                # If this is likely Paso 1 (no breakdown yet, no calculate_quote called),
                # and list_pieces was never called, force a retry with explicit instruction.
                if not _list_pieces_called and not _list_pieces_retry_done and not is_building:
                    # Skip guardrail for edificio — data comes from deterministic pipeline, not list_pieces
                    try:
                        _gq = await db.execute(select(Quote).where(Quote.id == quote_id))
                        _gquote = _gq.scalar_one_or_none()
                        _has_breakdown = _gquote and _gquote.quote_breakdown
                    except Exception:
                        _has_breakdown = True  # On error, don't block
                    # Check if any text mentions pieces/m² (Paso 1 content)
                    _resp_text = "".join(b.text for b in final_message.content if hasattr(b, "text") and b.text)
                    _looks_like_paso1 = any(kw in _resp_text.lower() for kw in ["m²", "m2", "pieza", "mesada", "confirma"])
                    if not _has_breakdown and _looks_like_paso1:
                        _list_pieces_retry_done = True
                        logging.warning(f"[guardrail] Paso 1 without list_pieces for {quote_id} — forcing retry")
                        # Inject correction and continue the loop
                        assistant_messages.append({"role": "assistant", "content": _serialize_content(final_message.content)})
                        assistant_messages.append({"role": "user", "content": [{"type": "text", "text": (
                            "[SISTEMA — ERROR PASO 1] ⛔ Mostraste piezas/m² SIN llamar a list_pieces. "
                            "DEBÉS llamar list_pieces con las piezas y usar sus valores EXACTOS (labels + total_m2). "
                            "Volvé a mostrar la tabla usando list_pieces. NO calcular m² manualmente."
                        )}]})
                        _loop_iterations += 1
                        continue

                assistant_messages.append({
                    "role": "assistant",
                    "content": _serialize_content(final_message.content),
                })
                break

            # Process tool calls
            tool_results = []
            _gen_docs_result: dict | None = None
            _paso2_rendered_out: str | None = None
            for tool_use in tool_use_blocks:
                if tool_use.name == "list_pieces":
                    _list_pieces_called = True
                # PR #441 (P3.1) — track tool name para el detector
                # de alucinaciones al cerrar el turno.
                _tools_called_this_turn.add(tool_use.name)
                yield {"type": "action", "content": f"⚙️ Ejecutando: {tool_use.name}..."}
                # PR #385 — tool call con input estructurado. Ya existía un
                # log ad-hoc; ahora pasa por `log_tool_call` que normaliza
                # el prefix + formato.
                log_tool_call(quote_id, tool_use.name, tool_use.input)
                # Audit: agent.tool_called.
                # Phase 2 — debug mode captura `tool_input` completo
                # para reproducir bugs de "qué se le envió al tool".
                # Sin debug, solo metadata (nombre + keys del input).
                _tool_started_at = time.monotonic()
                await _audit(
                    db, event_type="agent.tool_called", source="agent",
                    summary=f"Tool called: {tool_use.name}",
                    request=request, quote_id=quote_id,
                    payload={"tool": tool_use.name, "input_keys": sorted(list((tool_use.input or {}).keys()))},
                    debug_only_payload={"tool_input": tool_use.input},
                )

                # PR #423 — retry counter (Issue #422). Si esta tool ya
                # falló threshold veces en este turno del operador, NO la
                # ejecutamos: devolvemos un error sintético que fuerza a
                # Sonnet a parar y consultar al operador. Lógica aislada
                # en `retry_guard` (unit-tests + reuso futuro).
                if should_block_retry(tool_use.name, _tool_failure_count):
                    _prior = _tool_failure_count.get(tool_use.name, 0)
                    result = build_retry_block_result(tool_use.name, _prior)
                    logging.warning(
                        f"[retry-block:{quote_id}] tool={tool_use.name} "
                        f"count={_prior} BLOCKED — forcing operator "
                        f"consultation"
                    )
                else:
                    try:
                        result = await self._execute_tool(
                            tool_use.name,
                            tool_use.input,
                            quote_id=quote_id,
                            db=db,
                            conversation_history=messages,
                            current_user_message=user_message,
                            request=request,
                        )
                    except Exception as e:
                        logging.error(f"Tool execution error ({tool_use.name}): {e}", exc_info=True)
                        result = {"ok": False, "error": f"Error ejecutando {tool_use.name}: {str(e)}"}

                # PR #423 — contar el fallo (si lo hubo) DESPUÉS de la
                # ejecución. La pre-block check de arriba ya incluye los
                # bloqueos sintéticos como "fallo" (tienen ok=False), por
                # lo que el contador queda monotónicamente creciente
                # mientras la tool no se recupere. NO reseteamos con
                # éxitos intermedios — el contador acumula errores totales
                # por tool en el turno del operador.
                if is_tool_failure(result):
                    _new_count = increment_failure(tool_use.name, _tool_failure_count)
                    _err_preview = str(result.get("error", "?"))[:120]
                    logging.info(
                        f"[retry-counter:{quote_id}] tool={tool_use.name} "
                        f"count={_new_count} error={_err_preview}"
                    )

                # Log result summary
                # PR #385 — tool result REAL. El log anterior filtraba a
                # un subset de keys (`ok/total_ars/...`) que dejaba en `{}`
                # los resultados de catalog_batch_lookup, check_architect,
                # read_plan, etc. → era imposible saber qué devolvió. Ahora
                # loguea keys + valores primitivos y fingerprint para lo
                # complejo. Full dump con DEBUG_AGENT_PAYLOADS=1.
                try:
                    log_tool_result(quote_id, tool_use.name, result)
                except Exception:
                    pass
                # Audit: agent.tool_result. Capturamos elapsed + success
                # flag (derivado de result.ok cuando aplica). Output
                # serializado lo limita el sanitizer (2 KB default).
                _tool_elapsed_ms = int((time.monotonic() - _tool_started_at) * 1000)
                _tool_ok = (
                    bool(result.get("ok", True)) if isinstance(result, dict) else True
                )
                _tool_err = None
                if isinstance(result, dict) and result.get("ok") is False:
                    _tool_err = str(result.get("error", ""))[:500]
                await _audit(
                    db, event_type="agent.tool_result", source="agent",
                    summary=f"Tool result: {tool_use.name} ({'ok' if _tool_ok else 'fail'}, {_tool_elapsed_ms}ms)",
                    request=request, quote_id=quote_id,
                    payload={
                        "tool": tool_use.name,
                        "result_keys": sorted(list(result.keys())) if isinstance(result, dict) else None,
                    },
                    # Phase 2 — debug mode captura el `result` real del
                    # tool (precios del catálogo, breakdown del calculator,
                    # etc.) para reproducir bugs sin Railway logs.
                    debug_only_payload={"tool_result": result},
                    success=_tool_ok, error_message=_tool_err, elapsed_ms=_tool_elapsed_ms,
                )

                # ── M2 surface validator: compare list_pieces total vs planilla ──
                if tool_use.name == "list_pieces" and isinstance(result, dict) and result.get("ok"):
                    _lp_m2 = result.get("total_m2", 0)
                    if _expected_m2 is not None and _expected_m2 > 0:
                        _m2_diff = abs(_lp_m2 - _expected_m2)
                        if _m2_diff > 0.1:
                            result["_m2_validation_error"] = (
                                f"⛔ SUPERFICIE NO COINCIDE: tus piezas suman {_lp_m2:.2f} m² "
                                f"pero la planilla dice {_expected_m2:.2f} m². "
                                f"Revisá las cotas del plano y corregí las medidas."
                            )
                            logging.warning(f"[m2-validator] MISMATCH: pieces={_lp_m2:.2f} vs planilla={_expected_m2:.2f} (diff={_m2_diff:.2f})")
                        else:
                            logging.info(f"[m2-validator] OK: pieces={_lp_m2:.2f} vs planilla={_expected_m2:.2f} (diff={_m2_diff:.2f})")

                # read_plan returns native content blocks (list of image/text dicts)
                # to avoid inflating context with base64 inside JSON strings.
                # All other tools return dicts that get JSON-serialized.
                if isinstance(result, list):
                    # Native content blocks (image + text) — pass directly
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": result,
                    })
                else:
                    # Capture calculate_quote's deterministic Paso 2 and strip
                    # it from what Claude sees. Si queda dentro del tool_result
                    # JSON el modelo lo parafrasea con precios alucinados
                    # (Bug G: USD 337 vs el catálogo USD 363). Lo emitimos
                    # verbatim al stream más abajo.
                    if (
                        tool_use.name == "calculate_quote"
                        and isinstance(result, dict)
                        and result.get("ok")
                        and result.get("_paso2_rendered")
                    ):
                        _paso2_rendered_out = result["_paso2_rendered"]
                        result = {k: v for k, v in result.items() if k != "_paso2_rendered"}
                    try:
                        result_json = json.dumps(result, ensure_ascii=False)
                    except (TypeError, ValueError) as e:
                        logging.error(f"JSON serialization error for tool {tool_use.name}: {e}")
                        result_json = json.dumps({"ok": False, "error": f"Error serializando resultado de {tool_use.name}"}, ensure_ascii=False)

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": result_json,
                    })

                # Capture generate_documents result for canonical short-circuit below
                if tool_use.name == "generate_documents" and isinstance(result, dict) and result.get("ok"):
                    _gen_docs_result = result

            assistant_messages.append({"role": "assistant", "content": _serialize_content(final_message.content)})
            assistant_messages.append({"role": "user", "content": tool_results})

            # ── PASO 2 short-circuit ────────────────────────────────────────
            # Avoid letting Valentina paraphrase _paso2_rendered. El texto
            # determinístico lee el catálogo directo (fuente de verdad); el
            # LLM tiende a reescribirlo alucinando base prices (Bug G: ponía
            # USD 337 vs USD 363 del catálogo). Emitimos verbatim y cerramos
            # el turno — mismo patrón que el PASO 3 short-circuit más abajo.
            if _paso2_rendered_out:
                try:
                    yield {"type": "text", "content": _paso2_rendered_out}
                    assistant_messages.append({
                        "role": "assistant",
                        "content": [{"type": "text", "text": _paso2_rendered_out}],
                    })
                    break
                except Exception as _e:
                    logging.warning(f"paso2 short-circuit failed, falling back to LLM: {_e}")

            # ── PASO 3 short-circuit (single-material flow) ─────────────────
            # Avoid letting Valentina paraphrase generate_documents output
            # (she omits links / breaks long URLs across lines). Emit a
            # canonical, code-built response with all PDF/Excel/Drive links,
            # matching what the edificio flow already does.
            if _gen_docs_result is not None:
                try:
                    _lines = ["Documentos generados:", ""]
                    for _r in (_gen_docs_result.get("results") or []):
                        if not _r.get("ok"):
                            continue
                        _mat = _r.get("material") or "Material"
                        _lines.append(f"📄 **{_mat}**")
                        _pdf_drive = _r.get("drive_pdf_url")
                        _pdf_local = _r.get("pdf_url")
                        if _pdf_drive:
                            _lines.append(f"- [PDF en Drive]({_pdf_drive})")
                        elif _pdf_local:
                            _lines.append(f"- [Descargar PDF]({_pdf_local})")
                        _xls_drive = _r.get("drive_excel_url")
                        _xls_local = _r.get("excel_url")
                        if _xls_drive:
                            _lines.append(f"- [Excel en Drive]({_xls_drive})")
                        elif _xls_local:
                            _lines.append(f"- [Descargar Excel]({_xls_local})")
                        _lines.append("")
                    _wt = _gen_docs_result.get("warnings_text")
                    if _wt:
                        _lines.append(_wt)
                    _canonical = "\n".join(_lines).rstrip() + "\n"
                    yield {"type": "text", "content": _canonical}
                    assistant_messages.append({
                        "role": "assistant",
                        "content": [{"type": "text", "text": _canonical}],
                    })
                    break
                except Exception as _e:
                    logging.warning(f"paso3 short-circuit failed, falling back to LLM: {_e}")

            # Track if this iteration used visual tools (preserve context for next iteration)
            _last_had_visual_tool = any(t.name in VISUAL_TOOLS for t in tool_use_blocks)

            # Suppress text streaming during visual tool loops (hide monologue from operator)
            if _last_had_visual_tool:
                _suppress_text = True
                # Count read_plan calls and enforce limit
                for t in tool_use_blocks:
                    if t.name == "read_plan":
                        _read_plan_calls += 1
                if _read_plan_calls >= MAX_READ_PLAN_CALLS:
                    logging.warning(f"[read_plan limit] Hit {MAX_READ_PLAN_CALLS} calls — forcing analysis with what we have")
                    assistant_messages.append({"role": "assistant", "content": _serialize_content(final_message.content)})
                    assistant_messages.append({"role": "user", "content": tool_results})
                    assistant_messages.append({"role": "user", "content": [{"type": "text", "text": (
                        f"[SISTEMA] Alcanzaste el límite de {MAX_READ_PLAN_CALLS} llamadas a read_plan. "
                        "DEJÁ de hacer crops. Usá TODA la información que ya extrajiste de las páginas "
                        "y del PDF inline para dar tu análisis consolidado. Presentá: tipologías, cantidades, "
                        "medidas extraídas, material, notas, y preguntas comerciales faltantes. NO hagas más crops."
                    )}]})
                    await asyncio.sleep(0.1)
                    continue

            # Brief pause between loop iterations (minimal with Tier 1)
            await asyncio.sleep(0.1)

        # Save updated messages to DB
        try:
            updated_messages = db_messages + assistant_messages
            save_values = {"messages": updated_messages}

            # Try to extract client_name and material from conversation if not yet set
            # This ensures the dashboard shows useful info before PDF generation
            result = await db.execute(select(Quote).where(Quote.id == quote_id))
            current_quote = result.scalar_one_or_none()
            if current_quote:
                # PR #75 — skip extraction on DUAL_READ_CONFIRMED turn.
                # El early handler reemplaza user_message con un texto interno
                # ("si falta cliente o proyecto, pedilos; si ya están..."). El
                # regex de cliente matchea "cliente o proyecto" y .title() lo
                # transforma en client_name="O Proyecto", contaminando el
                # quote. En ese turno el operador NO ingresó nuevo texto;
                # client_name / project ya fueron extraídos en turnos previos.
                if _just_confirmed_dual_read:
                    extracted = {}
                    logging.info("[save] skip _extract_quote_info on DUAL_READ_CONFIRMED turn")
                else:
                    extracted = _extract_quote_info(user_message)
                # DB columns are VARCHAR(500). Truncate defensively to prevent
                # StringDataRightTruncationError when regex over-extracts a long span
                # (e.g. operator paste with no comma delimiter hitting end-of-message).
                _MAX_FIELD = 450
                _cn = (extracted.get("client_name") or "")[:_MAX_FIELD]
                _mat = (extracted.get("material") or "")[:_MAX_FIELD]
                _prj = (extracted.get("project") or "")[:_MAX_FIELD]
                # Sanitize: remove newlines and markdown noise from extracted values
                import re as _re_clean
                def _clean(s: str) -> str:
                    s = _re_clean.sub(r"[\r\n]+", " ", s)
                    s = _re_clean.sub(r"\*+", "", s)
                    return s.strip()
                if not current_quote.client_name and _cn:
                    save_values["client_name"] = _clean(_cn)[:_MAX_FIELD]
                if not current_quote.material and _mat:
                    save_values["material"] = _clean(_mat)[:_MAX_FIELD]
                if not current_quote.project and _prj:
                    save_values["project"] = _clean(_prj)[:_MAX_FIELD]

            await db.execute(
                update(Quote)
                .where(Quote.id == quote_id)
                .values(**save_values)
            )
            await db.commit()
            # PR #385 — persistencia final del turn completo (user +
            # todos los assistants del loop). Loguea la cantidad de turns
            # nuevos, preview del content y si se modificaron campos
            # derivados (client_name, material, project) del regex.
            try:
                _added_turns = [db_messages[-1]] if db_messages and db_messages[-1].get("role") == "user" else []
                _added_turns = _added_turns + list(assistant_messages or [])
                log_messages_persist(
                    quote_id,
                    flow="stream_chat-save",
                    added_turns=_added_turns,
                    total_count=len(updated_messages),
                )
                _extracted_keys = [k for k in ("client_name", "material", "project") if k in save_values]
                if _extracted_keys:
                    logging.info(
                        f"[trace:extract:{quote_id}] extracted fields from user_message: "
                        f"{ {k: save_values[k] for k in _extracted_keys} }"
                    )
            except Exception:
                pass
        except Exception as e:
            logging.error(f"Error saving conversation to DB: {e}", exc_info=True)
            try:
                await db.rollback()
            except Exception:
                pass

        # OPT-05: Per-quote cost summary + save to DB
        # Pricing: Sonnet input=$3/1M, output=$15/1M, cache_read=$0.30/1M, cache_write=$3.75/1M
        #          Opus input=$15/1M, output=$75/1M
        used_opus = "opus" in _modelos_usados
        total_cost = _total_cost_usd  # precios reales por modelo, sumados vuelta a vuelta
        logging.info(
            f"QUOTE COST SUMMARY [{quote_id}] — "
            f"iterations: {_loop_iterations}, "
            f"total_input: {_total_input_tokens}, "
            f"total_output: {_total_output_tokens}, "
            f"cache_read: {_total_cache_read}, "
            f"cache_write: {_total_cache_write}, "
            f"cost_usd: ${total_cost:.4f}"
        )

        # Save usage to DB
        try:
            from app.models.usage import TokenUsage
            usage_record = TokenUsage(
                quote_id=quote_id,
                input_tokens=_total_input_tokens,
                output_tokens=_total_output_tokens,
                cache_read_tokens=_total_cache_read,
                cache_write_tokens=_total_cache_write,
                model="+".join(sorted(_modelos_usados)) or "sonnet",
                cost_usd=round(total_cost, 6),
                iterations=_loop_iterations,
                origen="agente",
            )
            db.add(usage_record)
            await db.commit()
        except Exception as e:
            logging.warning(f"Could not save usage record: {e}")

        logging.info(f"[stream_chat] Yielding done for quote {quote_id}")
        log_sse_structural(quote_id, "done", "")
        yield {"type": "done", "content": ""}

    async def _execute_tool(self, name: str, inputs: dict, quote_id: str, db: AsyncSession, conversation_history: list | None = None, current_user_message: str = "", request=None) -> dict:
        logging.info(f"Tool call: {name} | quote: {quote_id}")
        if name == "list_pieces":
            # Detect is_edificio from the breakdown if persisted
            _is_edif = False
            _has_plan_ctx = False
            try:
                _qr = await db.execute(select(Quote).where(Quote.id == quote_id))
                _q = _qr.scalar_one_or_none()
                if _q:
                    _bd = _q.quote_breakdown or {}
                    _is_edif = bool(_bd.get("is_edificio") or _bd.get("building_step"))
                    # Plano detectado: hubo read_plan previo, o hay source_files
                    # con imagen/PDF, o el breakdown lo registró.
                    _has_plan_ctx = bool(
                        _bd.get("has_plan")
                        or _bd.get("plan_read")
                        or (_q.source_files and any(
                            (sf.get("filename") or "").lower().endswith(
                                (".pdf", ".jpg", ".jpeg", ".png", ".webp")
                            )
                            for sf in (_q.source_files or [])
                            if isinstance(sf, dict)
                        ))
                    )
            except Exception:
                pass

            # PR #25 — VALIDACIÓN ESTRICTA cuando hay plano adjunto.
            # Se exige tipo explícito por pieza + coherencia dims. Texto
            # puro (DINALE, Estudio 72) sigue sin cambios.
            if _has_plan_ctx and not _is_edif:
                _errs = _validate_plan_pieces(inputs.get("pieces", []))
                if _errs:
                    return {
                        "ok": False,
                        "error": (
                            "⛔ Piezas inválidas detectadas al leer el plano. "
                            "Releer el plano con atención a los rectángulos hachurados "
                            "(zócalos) y las vistas en planta vs elevación. "
                            "Errores:\n- " + "\n- ".join(_errs)
                        ),
                    }

            result = list_pieces(inputs["pieces"], is_edificio=_is_edif)
            # ── Persist Paso 1 pieces for Paso 2 consistency guardrail ──
            try:
                _qr = await db.execute(select(Quote).where(Quote.id == quote_id))
                _q = _qr.scalar_one_or_none()
                if _q:
                    _bd = dict(_q.quote_breakdown or {})
                    _bd["paso1_pieces"] = inputs["pieces"]
                    _bd["paso1_total_m2"] = result.get("total_m2")
                    await db.execute(update(Quote).where(Quote.id == quote_id).values(quote_breakdown=_bd))
                    await db.commit()
                    logging.info(f"[paso1] Persisted {len(inputs['pieces'])} pieces, total_m2={result.get('total_m2')}")

                    # PR #412 — render determinístico del Paso 1 (gemelo
                    # de `_paso2_rendered`). Inyectamos un string markdown
                    # listo para que el LLM lo emita verbatim, evitando
                    # que recalcule m² o sume mal las filas (caso DYSCON
                    # 9,43 vs 42,39). Ver system prompt para la regla
                    # "usar `_paso1_rendered` literal".
                    try:
                        from app.modules.quote_engine.calculator import (
                            build_deterministic_paso1,
                        )
                        result["_paso1_rendered"] = build_deterministic_paso1(
                            result,
                            client_name=_q.client_name,
                            project=_q.project,
                            material=_q.material,
                        )
                    except Exception as _e_p1:
                        logging.warning(
                            f"[paso1] build_deterministic_paso1 failed: {_e_p1}"
                        )
            except Exception as e:
                logging.warning(f"[paso1] Failed to persist pieces: {e}")
            return result
        elif name == "catalog_lookup":
            return catalog_lookup(inputs["catalog"], inputs["sku"])
        elif name == "catalog_batch_lookup":
            return catalog_batch_lookup(inputs["queries"])
        elif name == "check_stock":
            return check_stock(inputs["material_sku"])
        elif name == "check_architect":
            return check_architect(inputs["client_name"])
        elif name == "read_plan":
            return await read_plan(inputs["filename"], inputs.get("crop_instructions", []))
        elif name == "generate_documents":
            import uuid as uuid_mod

            # PR #416 — Guardrail post-Paso 2: bloquear generate_documents
            # cuando el último mensaje del operador NO es una confirmación
            # explícita. Caso DYSCON: "Armado frentín en mano de obra no
            # va." (51 chars, sin keyword de confirm) → Sonnet decidía
            # generar PDF directo en vez de recalcular. Resultado: PDF
            # con datos viejos.
            #
            # Filosofía: confirmación = whitelist positiva. Sin "confirmo"
            # / "dale" / "ok generá" / etc., NO se generan documentos —
            # se devuelve un error que fuerza al LLM a recalcular y
            # mostrar Paso 2 antes de re-intentar.
            #
            # Solo aplica si Paso 2 ya está hecho (`total_ars` poblado).
            # En el primer generate (post-confirmación inicial) `total_ars`
            # no existe todavía y el guardrail no entra.
            try:
                _gd_qr = await db.execute(select(Quote).where(Quote.id == quote_id))
                _gd_q = _gd_qr.scalar_one_or_none()
                _has_paso2 = bool(_gd_q and _gd_q.total_ars)
                if _has_paso2 and current_user_message:
                    _intent = _user_intent(current_user_message)
                    if _intent != "confirm":
                        logging.warning(
                            f"[guardrail-generate] BLOCKED generate_documents "
                            f"for {quote_id}: last user_message intent='{_intent}' "
                            f"(no explicit confirm). msg_preview="
                            f"{current_user_message[:120]!r}"
                        )
                        if _intent == "modify":
                            _err = (
                                "⛔ El operador pidió una modificación, NO una "
                                "confirmación. ANTES de generar documentos:\n"
                                "1. Llamá a `calculate_quote` con los valores "
                                "actualizados según el último mensaje.\n"
                                "2. Mostrá el Paso 2 nuevo completo (tabla + "
                                "MO + GRAND TOTAL).\n"
                                "3. Esperá una confirmación EXPLÍCITA del "
                                "operador (ej: 'Confirmo', 'Dale', 'OK generá') "
                                "antes de re-intentar generate_documents."
                            )
                        else:
                            _err = (
                                "⛔ El último mensaje del operador no es una "
                                "confirmación explícita. Pedí una confirmación "
                                "clara ('Confirmo', 'Dale', 'OK generá') antes "
                                "de llamar a generate_documents. Si el operador "
                                "pidió un cambio, recalculá primero."
                            )
                        return {"ok": False, "error": _err}
            except Exception as _e_guard:
                # Guard nunca debe romper el flow. Si falla la lectura,
                # logueamos y dejamos pasar — fallback al comportamiento
                # antiguo (Sonnet decide solo).
                logging.warning(
                    f"[guardrail-generate] check failed for {quote_id}: "
                    f"{_e_guard} (allowing through as fallback)"
                )

            quotes_data = inputs.get("quotes", [])
            # Backward compat: if old format with quote_data, wrap it
            if not quotes_data and "quote_data" in inputs:
                quotes_data = [inputs["quote_data"]]

            logging.info(f"generate_documents: {len(quotes_data)} material(s) to generate")

            # Populate material_price_base from catalog if missing. The
            # `generate_documents` tool schema doesn't expose this field to the
            # LLM, so we look it up here to enable validate_despiece's IVA
            # check. Without this the validator emitted "Falta
            # material_price_base" for every quote (DINALE 14/04/2026).
            _backfill_material_price_base(quotes_data)

            # ── Override LLM-built fields with canonical calc_result ──────
            # Issue DINALE 15/04/2026: el LLM construía sectors, piece_details,
            # mo_items con valores propios (a veces distintos del calc_result
            # real — ej: largos de mesada inventados/redondeados, descripciones
            # truncadas a solo el código). Reemplazamos esos campos con los
            # que persistió calculate_quote en quote.quote_breakdown.
            # Falla CERRADA: los montos/MO del PDF salen siempre del cálculo
            # persistido, nunca de lo que el LLM escribió en el payload.
            try:
                _unmatched = await _canonicalize_quotes_data_from_db(
                    quote_id, quotes_data, db
                )
            except Exception as _ce:
                logging.error(
                    f"[canonical-sectors] Could not canonicalize for {quote_id}: {_ce}"
                )
                return {
                    "ok": False,
                    "error": (
                        "No pude verificar el cálculo guardado de este presupuesto. "
                        "Llamá `calculate_quote` de nuevo y después `generate_documents`."
                    ),
                }
            if _unmatched:
                return {
                    "ok": False,
                    "error": (
                        f"No hay un cálculo guardado para: {', '.join(_unmatched)}. "
                        "Los montos del PDF salen solo de `calculate_quote`: llamalo "
                        "para ese material y después `generate_documents`."
                    ),
                }

            # Pre-flight checklist before generating
            all_warnings: list[str] = []
            for qdata in quotes_data:
                errors, warnings = _validate_quote_data(qdata)
                if errors:
                    error_list = "\n".join(f"❌ {e}" for e in errors)
                    return {
                        "ok": False,
                        "error": (
                            f"Pre-flight fallido para {qdata.get('material_name', '?')}:\n"
                            f"{error_list}\n\n"
                            f"PASOS OBLIGATORIOS (en este mismo turno, NO cierres el turno hasta completar):\n"
                            f"1. Corregí los datos faltantes/incorrectos arriba.\n"
                            f"2. Llamá `generate_documents` DE NUEVO con los datos completos.\n"
                            f"NO emitas texto explicativo final hasta que `generate_documents` haya devuelto OK."
                        ),
                    }
                all_warnings.extend(warnings)

                # Deep deterministic validation (safety net)
                deep = validate_despiece(qdata)
                from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision
                _deep_errs = errores_que_bloquean_emision(qdata)  # misma compuerta/interruptor que las demás vías (incluye anomalías sin confirmar)
                if _deep_errs:
                    error_list = "\n".join(f"❌ {e}" for e in _deep_errs)
                    return {
                        "ok": False,
                        "error": (
                            f"Validación profunda fallida para {qdata.get('material_name', '?')}:\n"
                            f"{error_list}\n\n"
                            f"PASOS OBLIGATORIOS PARA CORREGIR (en este mismo turno, NO termines la respuesta hasta completarlos):\n"
                            f"1. Llamá `calculate_quote` con las piezas correctas para obtener material_m2 y totales actualizados.\n"
                            f"2. Después del recálculo, llamá `generate_documents` DE NUEVO con los datos del nuevo cálculo.\n"
                            f"NO emitas texto explicativo ni cierres el turno hasta que `generate_documents` haya devuelto OK."
                        ),
                    }
                all_warnings.extend(deep.warnings)

            all_results = []

            # Load current quote for context
            cur_q = await db.execute(select(Quote).where(Quote.id == quote_id))
            cur_quote = cur_q.scalar_one_or_none()

            for idx, qdata in enumerate(quotes_data):
                mat_name = (qdata.get("material_name") or "").strip().upper()
                if idx == 0:
                    target_qid = quote_id
                else:
                    # Check if calculate_quote already created a quote for this material
                    from sqlalchemy import and_
                    target_qid = None
                    try:
                        client = qdata.get("client_name", cur_quote.client_name if cur_quote else "")
                        existing = await db.execute(select(Quote).where(Quote.client_name == client))
                        for eq in existing.scalars().all():
                            eq_mat = (eq.material or "").strip().upper()
                            if eq.id != quote_id and (eq_mat == mat_name or mat_name in eq_mat or eq_mat in mat_name):
                                target_qid = eq.id
                                logging.info(f"Reusing quote {target_qid} for material: {mat_name}")
                                break
                    except Exception as e:
                        logging.warning(f"Could not search for existing quote: {e}")

                    if not target_qid:
                        target_qid = str(uuid_mod.uuid4())
                        new_quote = Quote(
                            id=target_qid,
                            client_name=qdata.get("client_name", ""),
                            project=qdata.get("project", ""),
                            material=qdata.get("material_name"),
                            messages=list(cur_quote.messages or []) if cur_quote else [],
                            status=QuoteStatus.DRAFT,
                        )
                        db.add(new_quote)
                        await db.flush()
                        logging.info(f"Created independent quote {target_qid} for material: {qdata.get('material_name')}")

                # Use DB breakdown if it exists and material matches (from calculate_quote)
                existing_bd_result = await db.execute(select(Quote).where(Quote.id == target_qid))
                existing_bd_quote = existing_bd_result.scalar_one_or_none()
                if existing_bd_quote and existing_bd_quote.quote_breakdown:
                    db_bd = existing_bd_quote.quote_breakdown
                    db_material = (db_bd.get("material_name") or "").strip().upper()
                    valentina_material = (qdata.get("material_name") or "").strip().upper()
                    if db_material == valentina_material:
                        logging.info(f"Using DB breakdown for {target_qid} (material: {db_material})")
                        qdata = db_bd
                        # PR 2 — la emisión se valida contra lo GUARDADO, no contra lo que mandó el modelo:
                        # un error comercial crítico (1 ml por defecto, pieza sin medida, servicio perdido,
                        # cálculo viejo) impide emitir; el borrador queda guardado igual.
                        from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision

                        _crit_errores = errores_que_bloquean_emision(db_bd, enviado=existing_bd_quote.status == QuoteStatus.SENT)
                        if _crit_errores:
                            _lista = "\n".join(f"❌ {e}" for e in _crit_errores)
                            return {
                                "ok": False,
                                "error": (
                                    f"No se puede emitir el presupuesto de {db_bd.get('material_name', '?')}:\n{_lista}\n\n"
                                    "El borrador quedó guardado. Resolvé lo de arriba (o preguntale al operador) y volvé a emitir."
                                ),
                            }

                # PR #65 + #66 — first-wins para client_name y project CON
                # excepción retroactiva: si el valor existente parece
                # placeholder/junk ("O Proyecto", "Proyecto", "Cliente",
                # "Sin nombre", etc.), lo sobreescribimos con el nuevo.
                # Eso rescata quotes viejos contaminados por drift previo.
                # PR #434 — products_only: usar el helper que devuelve
                # el label desde sinks cuando _quote_mode==products_only.
                # Sin esto, generate_documents sobrescribía
                # `quote.material = ""` y el listado mostraba "—".
                from app.modules.quote_engine.products_only_detector import (
                    resolve_material_label_for_db,
                )
                save_vals = {
                    "material": resolve_material_label_for_db(qdata),
                    "total_ars": qdata.get("total_ars"),
                    "total_usd": qdata.get("total_usd"),
                    "quote_breakdown": qdata,
                }

                def _looks_placeholder(s: str) -> bool:
                    """¿El valor parece placeholder/junk en vez de nombre real?"""
                    if not s or not s.strip():
                        return True
                    _low = s.strip().lower()
                    _junk = {
                        "o proyecto", "proyecto", "el proyecto", "un proyecto",
                        "cliente", "el cliente", "la cliente", "sin nombre",
                        "nuevo", "nuevo presupuesto", "presupuesto", "borrador",
                        "tbd", "pendiente", "n/a", "na", "—", "-", "?", ".",
                    }
                    if _low in _junk:
                        return True
                    # Una sola letra también es placeholder (ej: "O", "X").
                    if len(_low) <= 2:
                        return True
                    return False

                _existing_cn = (existing_bd_quote.client_name if existing_bd_quote else "") or ""
                _existing_pj = (existing_bd_quote.project if existing_bd_quote else "") or ""
                _new_cn = (qdata.get("client_name") or "").strip()
                _new_pj = (qdata.get("project") or "").strip()
                # client_name: overwrite si DB vacío O si DB parece placeholder.
                if (_looks_placeholder(_existing_cn) or not _existing_cn.strip()) and _new_cn:
                    save_vals["client_name"] = _new_cn
                    if _existing_cn.strip():
                        logging.info(
                            f"[save] overwriting placeholder client_name "
                            f"'{_existing_cn}' → '{_new_cn}'"
                        )
                elif _existing_cn.strip() and _new_cn and _new_cn != _existing_cn:
                    logging.warning(
                        f"[save] generate_documents intentó cambiar client_name "
                        f"'{_existing_cn}' → '{_new_cn}' — preservando valor DB."
                    )
                # project: idem. Un project "inferred" (sugerido por el
                # sistema) es pisable por uno válido del operador.
                _existing_pj_inferred = bool(
                    existing_bd_quote
                    and isinstance(existing_bd_quote.quote_breakdown, dict)
                    and existing_bd_quote.quote_breakdown.get("project_source") == "inferred"
                )
                if (
                    _existing_pj_inferred
                    and _new_pj
                    and not _looks_placeholder(_new_pj)
                    and _new_pj != _existing_pj
                ):
                    save_vals["project"] = _new_pj
                    if isinstance(qdata, dict):
                        qdata = {k: v for k, v in qdata.items() if k != "project_source"}
                        save_vals["quote_breakdown"] = qdata
                    logging.info(
                        f"[save] overwriting inferred project "
                        f"'{_existing_pj}' → '{_new_pj}'"
                    )
                elif (_looks_placeholder(_existing_pj) or not _existing_pj.strip()) and _new_pj:
                    save_vals["project"] = _new_pj
                    if _existing_pj.strip():
                        logging.info(
                            f"[save] overwriting placeholder project "
                            f"'{_existing_pj}' → '{_new_pj}'"
                        )
                elif _existing_pj.strip() and _new_pj and _new_pj != _existing_pj:
                    logging.warning(
                        f"[save] generate_documents intentó cambiar project "
                        f"'{_existing_pj}' → '{_new_pj}' — preservando valor DB."
                    )
                logging.info(f"Saving quote data {target_qid}: {save_vals}")
                await db.execute(update(Quote).where(Quote.id == target_qid).values(**save_vals))

                # PR #439 (P1.3) — inyectar `notes` desde la columna
                # `Quote.notes` al qdata antes de generar documentos.
                # Antes el operador editaba notas via REST/EditableField,
                # se persistían en columna pero NUNCA llegaban al PDF
                # ni Excel (`_generate_pdf` / `_generate_excel` leen de
                # `data["notes"]` pero el handler no lo metía). Caso
                # observado en el análisis de modificabilidad 29/04/2026.
                try:
                    _notes_q = await db.execute(select(Quote).where(Quote.id == target_qid))
                    _notes_quote = _notes_q.scalar_one_or_none()
                    if _notes_quote and _notes_quote.notes:
                        qdata["notes"] = _notes_quote.notes
                except Exception as _e_notes:
                    # No bloquear generación si la lectura falla.
                    logging.warning(
                        f"[notes-inject] Could not read Quote.notes for "
                        f"{target_qid}: {_e_notes}"
                    )

                # Generate PDF + Excel
                result = await generate_documents(target_qid, qdata)
                logging.info(f"generate_documents [{idx}] {qdata.get('material_name')}: ok={result.get('ok')}, error={result.get('error')}")

                drive_result: dict = {}
                # Read existing drive_url before overwriting (preserve if new upload fails)
                _qr = await db.execute(select(Quote).where(Quote.id == target_qid))
                _cur = _qr.scalar_one_or_none()
                existing_drive_url = _cur.drive_url if _cur else None

                first_drive_url = None
                first_drive_file_id = None
                _drive_pdf_url = None
                _drive_excel_url = None
                if result.get("ok"):
                    # Only promote status to VALIDATED on first generation
                    # (draft/pending). On regeneration (already validated/sent),
                    # preserve current status — operator controls transitions.
                    doc_values: dict = {
                        "pdf_url": result.get("pdf_url"),
                        "excel_url": result.get("excel_url"),
                    }
                    if not _cur or _cur.status in (
                        QuoteStatus.DRAFT, QuoteStatus.PENDING
                    ):
                        doc_values["status"] = QuoteStatus.VALIDATED.value

                    # PR #442 — append a `change_history` el evento de
                    # generación para que `_compute_pdf_outdated`
                    # tenga el timestamp y pueda decidir si el PDF está
                    # desactualizado tras edits posteriores. Sin esta
                    # entry, quotes nuevos quedarían sin tracking y el
                    # banner del frontend no aparecería.
                    try:
                        from datetime import datetime as _dt_pdf_track
                        _gen_history = list(_cur.change_history or []) if _cur else []
                        _gen_history.append({
                            "timestamp": _dt_pdf_track.now().isoformat(),
                            "action": "generate_docs",
                            "pdf_url": result.get("pdf_url"),
                            "excel_url": result.get("excel_url"),
                        })
                        doc_values["change_history"] = _gen_history
                    except Exception as _e_hist:
                        logging.warning(
                            f"[generate_docs-history] could not append "
                            f"to change_history for {target_qid}: {_e_hist}"
                        )

                    await db.execute(
                        update(Quote).where(Quote.id == target_qid).values(**doc_values)
                    )

                    # Upload PDF + Excel to Drive individually + build files_v2
                    # NOTE: old Drive files are deleted AFTER successful upload (not before)
                    from app.modules.agent.tools.drive_tool import upload_single_file_to_drive, delete_drive_file
                    from app.core.static import OUTPUT_DIR as _FOUT
                    old_drive_file_id = _cur.drive_file_id if _cur else None
                    files_v2_items = []
                    first_drive_url = None
                    first_drive_file_id = None
                    _drive_pdf_url = None
                    _drive_excel_url = None
                    mat_label = (qdata.get("material_name") or "").replace(" ", "_").lower()[:30]
                    subfolder = qdata.get("client_name", "")

                    for kind, url_key in [("pdf", "pdf_url"), ("excel", "excel_url")]:
                        local_url = result.get(url_key)
                        if not local_url:
                            continue
                        local_path = str(_FOUT / local_url.replace("/files/", "", 1)) if local_url.startswith("/files/") else ""
                        filename = local_url.split("/")[-1] if local_url else ""

                        drive_info = {}
                        if local_path:
                            try:
                                import os as _os_drive
                                _file_size = _os_drive.path.getsize(local_path) if _os_drive.path.exists(local_path) else -1
                                logging.info(f"Drive upload starting: {kind} | path={local_path} | size={_file_size} bytes | subfolder={subfolder}")
                                dr = await upload_single_file_to_drive(local_path, subfolder)
                                if dr.get("ok"):
                                    drive_info = {
                                        "drive_file_id": dr["file_id"],
                                        "drive_url": dr["drive_url"],
                                        "drive_download_url": dr["drive_download_url"],
                                    }
                                    if not first_drive_url:
                                        first_drive_url = dr["drive_url"]
                                        first_drive_file_id = dr["file_id"]
                                    if kind == "pdf":
                                        _drive_pdf_url = dr["drive_url"]
                                    elif kind == "excel":
                                        _drive_excel_url = dr["drive_url"]
                                    logging.info(f"Drive upload OK: {kind} | file_id={dr['file_id']} | url={dr['drive_url']}")
                                else:
                                    logging.error(f"Drive upload returned error: {kind} | {dr.get('error', 'unknown')}")
                            except Exception as e:
                                logging.error(f"Drive upload EXCEPTION for {filename}: {e}", exc_info=True)

                        files_v2_items.append({
                            "kind": kind,
                            "scope": "self",
                            "owner_quote_id": target_qid,
                            "file_key": f"{mat_label}:{kind}",
                            "filename": filename,
                            "local_path": local_path,
                            "local_url": local_url,
                            **({f"drive_{k}": v for k, v in drive_info.items()} if drive_info else {}),
                        })

                    # Delete old Drive file ONLY after new upload succeeded
                    if first_drive_url and old_drive_file_id:
                        try:
                            await delete_drive_file(old_drive_file_id)
                            logging.info(f"Deleted old Drive file {old_drive_file_id} for quote {target_qid}")
                        except Exception as e:
                            logging.warning(f"Could not delete old Drive file {old_drive_file_id}: {e}")

                    # Persist files_v2 + legacy drive_url
                    try:
                        # Re-read quote for fresh breakdown (previous commit expired _cur)
                        _fresh_r = await db.execute(select(Quote).where(Quote.id == target_qid))
                        _fresh_q = _fresh_r.scalar_one_or_none()
                        _cur_bd = dict(_fresh_q.quote_breakdown) if _fresh_q and _fresh_q.quote_breakdown else {}
                        _cur_bd["files_v2"] = {"items": files_v2_items}
                        drive_update = {"quote_breakdown": _cur_bd}
                        if first_drive_url:
                            drive_update["drive_url"] = first_drive_url
                            drive_update["drive_file_id"] = first_drive_file_id
                        if _drive_pdf_url:
                            drive_update["drive_pdf_url"] = _drive_pdf_url
                        if _drive_excel_url:
                            drive_update["drive_excel_url"] = _drive_excel_url
                        await db.execute(
                            update(Quote).where(Quote.id == target_qid).values(**drive_update)
                        )
                    except Exception as e:
                        logging.warning(f"files_v2 persist failed for {target_qid}: {e}")

                # Audit: docs.generated. Punto canónico único por quote;
                # incluye drive ids → cubre lo que sería `drive.uploaded`.
                #
                # Honestidad operativa (E2E test #4): `success` cubre
                # **tanto** la generación local como el upload a Drive.
                # Si la generación local OK pero Drive falló (drive_pdf_url
                # IS NULL después de intentar subir), success=False con
                # error_message explícito. Antes mentíamos `success=True`
                # aunque Drive fallara silenciosamente.
                _gen_ok = bool(result.get("ok"))
                _drive_attempted = result.get("ok") is True
                _drive_failed = (
                    _drive_attempted and not (_drive_pdf_url and _drive_excel_url)
                )
                _audit_success = _gen_ok and not _drive_failed
                _audit_error: str | None = None
                if not _gen_ok:
                    _audit_error = str(result.get("error", ""))[:500]
                elif _drive_failed:
                    _missing = []
                    if not _drive_pdf_url:
                        _missing.append("PDF")
                    if not _drive_excel_url:
                        _missing.append("Excel")
                    _audit_error = (
                        f"Drive upload failed for: {', '.join(_missing)} "
                        f"(local generation OK, Drive returned no url)"
                    )
                await _audit(
                    db, event_type="docs.generated", source="docs",
                    summary=f"Documents generated for {qdata.get('material_name','?')} ({'ok' if _audit_success else 'partial-fail'})",
                    request=request, quote_id=target_qid,
                    payload={
                        "material": qdata.get("material_name"),
                        "pdf_url": result.get("pdf_url"),
                        "excel_url": result.get("excel_url"),
                        "drive_pdf_url": _drive_pdf_url,
                        "drive_excel_url": _drive_excel_url,
                        "drive_file_id": first_drive_file_id,
                        "local_gen_ok": _gen_ok,
                        "drive_ok": not _drive_failed,
                    },
                    success=_audit_success,
                    error_message=_audit_error,
                )
                # Single atomic commit per quote — all DB changes together
                try:
                    await db.commit()
                except Exception as e:
                    logging.error(f"Failed to commit quote {target_qid}: {e}", exc_info=True)
                    try:
                        await db.rollback()
                    except Exception:
                        pass
                    return {"ok": False, "error": f"Error guardando quote: {str(e)[:200]}"}

                # Use new drive_url if upload succeeded, else preserve existing
                final_drive_url = first_drive_url or existing_drive_url
                all_results.append({
                    "quote_id": target_qid,
                    "material": qdata.get("material_name"),
                    "ok": result.get("ok", False),
                    "pdf_url": result.get("pdf_url"),
                    "excel_url": result.get("excel_url"),
                    "drive_url": final_drive_url if result.get("ok") else None,
                    "drive_pdf_url": _drive_pdf_url,
                    "drive_excel_url": _drive_excel_url,
                    "error": result.get("error"),
                })
                # Caso de la IA: se guarda al generar el PDF. Nunca frena la generación.
                if result.get("ok"):
                    try:
                        from app.modules.quote_engine.casos_ia import registrar_caso_en_sesion_propia
                        await registrar_caso_en_sesion_propia(target_qid)
                    except Exception as e:  # noqa: BLE001
                        logging.warning(f"[casos_ia] no se pudo registrar el caso de {target_qid} (agente): {type(e).__name__}: {e}")

            # PR #24 — Generar PDF de Condiciones para cada quote edificio.
            # Anexo legal/comercial separado del presupuesto (template fijo
            # de config.condiciones_edificio + plazo del quote). Best-effort:
            # si falla no aborta la generación de docs.
            for r in all_results:
                if not r.get("ok"):
                    continue
                target_qid = r["quote_id"]
                try:
                    _q_res = await db.execute(select(Quote).where(Quote.id == target_qid))
                    _q = _q_res.scalar_one_or_none()
                    if not _q or not _q.is_building:
                        continue
                    # Plazo: leer del calc_result persistido si existe
                    _bd = _q.quote_breakdown if isinstance(_q.quote_breakdown, dict) else {}
                    _plazo = _bd.get("delivery_days") or _bd.get("plazo")
                    from app.modules.agent.tools.condiciones_tool import (
                        generate_condiciones_pdf,
                    )
                    rec = await generate_condiciones_pdf(db, target_qid, plazo_override=_plazo)
                    r["condiciones_pdf_url"] = rec.get("pdf_url")
                    r["condiciones_drive_url"] = rec.get("drive_url")
                except Exception as _ce:
                    logging.warning(
                        f"[condiciones] Could not generate PDF for {target_qid}: {_ce}"
                    )

            result = {"ok": True, "generated": len(all_results), "results": all_results}
            if all_warnings:
                result["warnings"] = all_warnings
                result["warnings_text"] = "⚠️ Warnings:\n" + "\n".join(f"• {w}" for w in all_warnings)
            return result

        elif name == "update_quote":
            updates = inputs.get("updates", {})
            # PR #436 — `delivery_days` se acepta pero NO va a una columna
            # de Quote (no existe). Vive solo en `quote_breakdown` JSON.
            # Operador escribe "cambiá la demora a 30 días" → Sonnet
            # llama update_quote(delivery_days=...). Antes el handler lo
            # filtraba silenciosamente del `clean` y respondía "ok" sin
            # tocar nada → Sonnet le decía al operador "cambiado" mientras
            # la DB seguía con la demora vieja (caso DYSCON 29/04/2026).
            _COLUMN_FIELDS = UPDATE_QUOTE_COLUMN_FIELDS
            _BREAKDOWN_ONLY_FIELDS = UPDATE_QUOTE_BREAKDOWN_FIELDS

            # Validate: montos/material (resultado del cálculo) y cualquier
            # campo desconocido → reject loud (don't silently drop).
            _field_error = _check_update_quote_fields(updates)
            if _field_error:
                return _field_error

            clean_columns = {
                k: v for k, v in updates.items()
                if k in _COLUMN_FIELDS and v is not None
            }
            clean_breakdown_only = {
                k: v for k, v in updates.items()
                if k in _BREAKDOWN_ONLY_FIELDS and v is not None
            }
            if not clean_columns and not clean_breakdown_only:
                return {"ok": False, "error": "No hay campos válidos para actualizar"}

            # Pasar a «validado»/«enviado» es emitir: la misma compuerta que PATCH /status (antes esta herramienta
            # escribía el estado directo y se saltaba los errores críticos y las anomalías sin confirmar).
            if str(clean_columns.get("status") or "").lower() in ("validated", "sent"):
                _gate_q = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
                from app.modules.agent.tools.validation_tool import errores_que_bloquean_emision

                _gate_errores = errores_que_bloquean_emision(dict(_gate_q.quote_breakdown or {}), enviado=_gate_q.status == QuoteStatus.SENT) if _gate_q is not None else []
                if _gate_errores:
                    return {
                        "ok": False,
                        "error": "No se puede marcar como validado/enviado: " + " · ".join(_gate_errores)
                                 + " Resolvelo (o pedile al operador que lo confirme) antes de emitir.",
                    }

            logging.info(
                f"update_quote {quote_id}: columns={clean_columns} "
                f"breakdown_only={clean_breakdown_only}"
            )

            # Build the breakdown patch — incluye fields que VIVEN solo
            # en breakdown (delivery_days) + sincros para client_name/
            # project que también viven en breakdown como espejo.
            q_result = await db.execute(select(Quote).where(Quote.id == quote_id))
            q_obj = q_result.scalar_one_or_none()
            if q_obj and q_obj.quote_breakdown:
                bd = dict(q_obj.quote_breakdown)
                changed = False
                if "client_name" in clean_columns and bd.get("client_name") != clean_columns["client_name"]:
                    bd["client_name"] = clean_columns["client_name"]
                    changed = True
                if "project" in clean_columns and bd.get("project") != clean_columns["project"]:
                    bd["project"] = clean_columns["project"]
                    # Si reemplaza una sugerencia (o una edición previa) es
                    # una edición del operador → "edited" (chip EDITADO); si
                    # no, viene del brief y no lleva marca.
                    if bd.get("project_source") in ("inferred", "edited"):
                        bd["project_source"] = "edited"
                    else:
                        bd.pop("project_source", None)
                    changed = True
                # PR #436 — campos que viven solo en breakdown.
                for k, v in clean_breakdown_only.items():
                    if bd.get(k) != v:
                        bd[k] = v
                        changed = True
                # Si el operador fija el project (aunque coincida con el
                # sugerido), deja de ser "inferred".
                if (
                    "project" in clean_columns
                    and bd.get("project_source") == "inferred"
                ):
                    bd["project_source"] = "edited"
                    changed = True
                if changed:
                    clean_columns["quote_breakdown"] = bd
            elif clean_breakdown_only:
                # No hay breakdown todavía pero el operador quiere setear
                # delivery_days. Crear un breakdown mínimo con esos campos.
                clean_columns["quote_breakdown"] = dict(clean_breakdown_only)

            if clean_columns:
                await db.execute(
                    update(Quote)
                    .where(Quote.id == quote_id)
                    .values(**clean_columns)
                )
                await db.commit()
            return {
                "ok": True,
                "updated_fields": list(clean_columns.keys()) + list(clean_breakdown_only.keys()),
            }
        elif name == "calculate_quote":
            save_to_qid = inputs.pop("target_quote_id", None) or quote_id

            # ── Un presupuesto por material: cada cálculo va al hermano de SU material ──
            # Antes, tres cálculos seguidos (uno por material) se guardaban encima del mismo presupuesto y
            # solo sobrevivía el último.
            try:
                from app.modules.agent.material_siblings import hermano_para_material
                _qq = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                if _qq is not None:
                    _dest, _hay = await hermano_para_material(db, _qq, inputs.get("material"))
                    if _hay and _dest is None:
                        return {
                            "ok": False,
                            "error": (
                                f"El material «{inputs.get('material')}» no es de ninguno de los presupuestos de este "
                                "pedido. No lo calcules acá: avisale al operador que ese material no está confirmado "
                                "en el Paso 2."
                            ),
                        }
                    if _hay and _dest is not None and _dest.id != save_to_qid:
                        logging.info(f"[material-gate] cálculo de {inputs.get('material')!r}: {save_to_qid} → {_dest.id}")
                        save_to_qid = _dest.id
            except Exception as _e_mg:  # noqa: BLE001
                logging.warning(f"[material-gate] no se pudo decidir el destino: {_e_mg}")

            # ── Auto-create independent quote for different material ──
            # Create a NEW quote only when operator explicitly wants alternatives
            # (quote already has docs/validated). In DRAFT without docs, overwrite
            # the same quote — operator is editing, not adding alternatives.
            try:
                check_q = await db.execute(select(Quote).where(Quote.id == save_to_qid))
                check_quote = check_q.scalar_one_or_none()
                has_docs = check_quote and (check_quote.pdf_url or check_quote.status in ("validated", "sent"))
                if check_quote and check_quote.quote_breakdown and has_docs:
                    existing_mat = (check_quote.quote_breakdown.get("material_name") or "").strip().upper()
                    new_mat = (inputs.get("material") or "").strip().upper()
                    same_material = (
                        existing_mat == new_mat
                        or existing_mat in new_mat
                        or new_mat in existing_mat
                    )
                    if existing_mat and new_mat and not same_material:
                        # Check if an independent quote for this material already exists
                        # (same client + project + material)
                        from sqlalchemy import and_
                        existing_result = await db.execute(
                            select(Quote).where(
                                and_(
                                    Quote.client_name == (check_quote.client_name or ""),
                                    Quote.material == inputs.get("material"),
                                )
                            )
                        )
                        existing_match = None
                        for eq in existing_result.scalars().all():
                            if eq.id != save_to_qid:
                                existing_match = eq
                                break

                        if existing_match:
                            save_to_qid = existing_match.id
                            logging.info(f"Reusing existing independent quote {save_to_qid} for material {new_mat}")
                        else:
                            import uuid as _uuid
                            new_qid = str(_uuid.uuid4())
                            # Copy messages from original quote
                            new_quote = Quote(
                                id=new_qid,
                                client_name=check_quote.client_name,
                                project=check_quote.project,
                                material=inputs.get("material"),
                                messages=list(check_quote.messages or []),
                                status=QuoteStatus.DRAFT,
                            )
                            db.add(new_quote)
                            await db.flush()
                            save_to_qid = new_qid
                            logging.info(f"Created independent quote {new_qid} for material {new_mat} (original: {quote_id})")
            except Exception as e:
                logging.warning(f"Could not check material conflict for {save_to_qid}: {e}")

            # ── Defensive: preserve params from existing breakdown ──
            # If Valentina omits pileta/anafe/etc but the existing breakdown
            # had them, auto-inject UNLESS the operator explicitly asked to remove them.
            _integrada_confirmada = False
            try:
                existing_q = await db.execute(select(Quote).where(Quote.id == save_to_qid))
                existing_quote = existing_q.scalar_one_or_none()
                # La localidad confirmada en el Paso 2 (columna) gana sobre la que el modelo relee del brief:
                # antes el operador corregía la localidad y el cálculo cobraba el flete de la anterior.
                _loc_col = (getattr(existing_quote, "localidad", None) or "").strip() if existing_quote else ""
                if (existing_quote and (existing_quote.quote_breakdown or {}).get("localidad_source") == "defecto"
                        and (inputs.get("localidad") or "").strip()):
                    _loc_col = ""  # la de defecto no le gana a la que leyó el modelo
                if _loc_col and (inputs.get("localidad") or "").strip().lower() != _loc_col.lower():
                    logging.info(
                        f"[localidad-wins] calculate_quote · localidad del quote {save_to_qid} "
                        f"({_loc_col!r}) gana sobre la del LLM ({inputs.get('localidad')!r})"
                    )
                    inputs["localidad"] = _loc_col
                # Fallback determinístico: si el LLM manda project vacío o
                # placeholder y el quote ya tiene uno válido (p.ej. el sugerido
                # por el sistema), usarlo en vez de rechazar el cálculo.
                if (
                    existing_quote
                    and is_placeholder_project(inputs.get("project"))
                    and not is_placeholder_project(existing_quote.project)
                ):
                    inputs["project"] = existing_quote.project.strip()
                    logging.info(
                        f"[project-fallback] calculate_quote sin project válido · "
                        f"usando el del quote {save_to_qid}: {inputs['project']!r}"
                    )
                # La obra fijada por el operador/brief (columna válida sin marca
                # "inferred") gana sobre lo que mande el LLM. Si es inferida, un
                # valor válido del LLM la pisa (comportamiento previo).
                elif (
                    existing_quote
                    and not is_placeholder_project(existing_quote.project)
                    and not (
                        isinstance(existing_quote.quote_breakdown, dict)
                        and existing_quote.quote_breakdown.get("project_source") == "inferred"
                    )
                    and (inputs.get("project") or "").strip() != existing_quote.project.strip()
                ):
                    logging.info(
                        f"[project-wins] calculate_quote · la obra fijada del quote "
                        f"{save_to_qid} ({existing_quote.project.strip()!r}) gana sobre "
                        f"la del LLM ({inputs.get('project')!r})"
                    )
                    inputs["project"] = existing_quote.project.strip()
                if existing_quote and existing_quote.quote_breakdown:
                    ebd = existing_quote.quote_breakdown
                    msg_lower = current_user_message.lower()

                    # Detect pileta from breakdown field OR from mo_items descriptions
                    existing_pileta = ebd.get("pileta")
                    if not existing_pileta:
                        # Infer from MO items if breakdown was saved without pileta field
                        for mo in ebd.get("mo_items", []):
                            desc = (mo.get("description") or "").lower()
                            if "pegado pileta" in desc or "pegadopileta" in desc:
                                existing_pileta = "empotrada_johnson"
                                break
                            elif "pileta apoyo" in desc or "agujero apoyo" in desc:
                                existing_pileta = "apoyo"
                                break
                            elif "pileta" in desc and "agujero" in desc:
                                existing_pileta = "empotrada_cliente"
                                break

                    # Detect anafe from breakdown field OR from mo_items
                    existing_anafe = ebd.get("anafe", False)
                    if not existing_anafe:
                        for mo in ebd.get("mo_items", []):
                            if "anafe" in (mo.get("description") or "").lower():
                                existing_anafe = True
                                break

                    # Check if operator is explicitly removing something
                    removing_pileta = any(kw in msg_lower for kw in ["sin pileta", "sacar pileta", "quitar pileta", "remover pileta", "sin agujero", "sacar agujero"])
                    removing_anafe = any(kw in msg_lower for kw in ["sin anafe", "sacar anafe", "quitar anafe", "remover anafe"])

                    # Integrada ya confirmada: el modelo no la cambia por otra si el operador no habló de eso.
                    if not removing_pileta:
                        _vigente = integrada_vigente(existing_pileta, inputs.get("pileta"), msg_lower)
                        if _vigente:
                            inputs["pileta"] = _vigente
                        _integrada_confirmada = es_integrada(existing_pileta) and es_integrada(inputs.get("pileta") or existing_pileta)
                        if ebd.get("pileta_integradas") and not (inputs.get("pileta_integradas") and habla_de_integrada(msg_lower)):
                            inputs["pileta_integradas"] = dict(ebd["pileta_integradas"])

                    # Auto-inject pileta if it existed and operator didn't remove it
                    if not inputs.get("pileta") and existing_pileta and not removing_pileta:
                        inputs["pileta"] = existing_pileta
                        logging.info(f"Auto-preserved pileta={existing_pileta} from existing breakdown for {save_to_qid}")

                    # Auto-inject anafe if it existed and operator didn't remove it
                    if not inputs.get("anafe") and existing_anafe and not removing_anafe:
                        inputs["anafe"] = existing_anafe
                        logging.info(f"Auto-preserved anafe={existing_anafe} from existing breakdown for {save_to_qid}")

                    # Auto-inject frentin/pulido
                    existing_frentin = ebd.get("frentin", False)
                    if not existing_frentin:
                        for mo in ebd.get("mo_items", []):
                            if "frentin" in (mo.get("description") or "").lower() or "regrueso" in (mo.get("description") or "").lower():
                                existing_frentin = True
                                break
                    if not inputs.get("frentin") and existing_frentin:
                        inputs["frentin"] = True

                    existing_pulido = ebd.get("pulido", False)
                    if not existing_pulido:
                        for mo in ebd.get("mo_items", []):
                            if "pulido" in (mo.get("description") or "").lower():
                                existing_pulido = True
                                break
                    if not inputs.get("pulido") and existing_pulido:
                        inputs["pulido"] = True

                    # Auto-inject inglete
                    if not inputs.get("inglete") and ebd.get("inglete"):
                        inputs["inglete"] = True

                    # PR #41 — carry-over de flags de MO/flete previos al
                    # recalcular. Antes solo se preservaban pileta/anafe/
                    # frentin/pulido/inglete. Con esto, 'cambiar material' o
                    # cualquier recálculo mantiene 'sin flete', '5% sobre MO',
                    # y las cantidades ya acordadas.
                    # Detect "re-add flete" operator phrases — si el operador
                    # pide reactivar el flete, no preservar el skip_flete
                    # previo (aunque ebd lo tenga en True).
                    _re_add_flete = any(kw in msg_lower for kw in [
                        "agregar flete", "volver a agregar flete", "con flete",
                        "volver flete", "re agregar flete", "poner flete",
                    ])
                    from app.modules.quote_engine.flete_authority import fletes_del_mensaje, pide_fletes
                    _fletes = fletes_del_mensaje(current_user_message)
                    if (
                        "skip_flete" not in inputs
                        and ebd.get("skip_flete")
                        and not _re_add_flete
                        and not pide_fletes(current_user_message)
                    ):
                        inputs["skip_flete"] = True
                        logging.info(f"Auto-preserved skip_flete=True from breakdown for {save_to_qid}")
                    if (
                        not inputs.get("mo_discount_pct")
                        and ebd.get("mo_discount_pct")
                        and not wants_discount_removed(current_user_message)
                    ):
                        inputs["mo_discount_pct"] = ebd["mo_discount_pct"]
                        logging.info(f"Auto-preserved mo_discount_pct={ebd['mo_discount_pct']} from breakdown for {save_to_qid}")
                    # La cantidad que dice ESTE mensaje manda; recién después la guardada.
                    if not inputs.get("flete_qty") and ebd.get("flete_qty"):
                        inputs["flete_qty"] = _fletes or ebd["flete_qty"]
                        logging.info(f"Auto-set flete_qty={inputs['flete_qty']} (mensaje/desglose) for {save_to_qid}")
                    if inputs.get("pulido") and not inputs.get("pulido_ml") and "pulido" not in msg_lower:
                        inputs["pulido_ml"] = ebd.get("pulido_ml") or 0
                    if not inputs.get("tomas_qty") and ebd.get("tomas_qty"):
                        inputs["tomas_qty"] = ebd["tomas_qty"]
                        logging.info(f"Auto-preserved tomas_qty={ebd['tomas_qty']} from breakdown for {save_to_qid}")
                    if not inputs.get("pileta_qty") and ebd.get("pileta_qty") and (ebd["pileta_qty"] or 0) > 1:
                        inputs["pileta_qty"] = ebd["pileta_qty"]
                        logging.info(f"Auto-preserved pileta_qty={ebd['pileta_qty']} from breakdown for {save_to_qid}")
            except Exception as e:
                logging.warning(f"Could not check existing breakdown for {save_to_qid}: {e}")

            # ── Pileta signal: structured field first, keywords fallback ──
            if not inputs.get("pileta"):
                # 1. Structured signal: read pileta field from Quote model (set by chatbot)
                try:
                    _pq = await db.execute(select(Quote).where(Quote.id == save_to_qid))
                    _pileta_quote = _pq.scalar_one_or_none()
                    if _pileta_quote and _pileta_quote.pileta:
                        inputs["pileta"] = _pileta_quote.pileta
                        logging.info(f"Pileta from quote field: {_pileta_quote.pileta} for {save_to_qid}")
                except Exception as e:
                    logging.warning(f"Could not read pileta field from quote {save_to_qid}: {e}")

            # El operador contestó «No lleva pileta» en el Paso 2: manda sobre lo que diga el modelo o el texto.
            try:
                _np = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                if _np is not None and (_np.quote_breakdown or {}).get("pileta_qty_cero"):
                    inputs["pileta"] = None
                    inputs["pileta_qty"] = 0
                    inputs["pileta_apoyo_extra"] = 0
                    inputs.pop("pileta_integradas", None)
                    inputs.pop("pileta_sku", None)
                    inputs.pop("pileta_modelos", None)
            except Exception as _e_np:  # noqa: BLE001
                logging.warning(f"[pileta-no-lleva] no se pudo evaluar: {_e_np}")

            # Gather all operator text for keyword detection (used in multiple checks)
            _pileta_all_text = current_user_message.lower()
            if conversation_history:
                for msg in conversation_history:
                    if msg.get("role") == "user":
                        c = msg.get("content", "")
                        if isinstance(c, str):
                            _pileta_all_text += " " + c.lower()
                        elif isinstance(c, list):
                            for blk in c:
                                if isinstance(blk, dict) and blk.get("type") == "text":
                                    _pileta_all_text += " " + blk.get("text", "").lower()

            # Piletas de tipos mezclados (Johnson en la cocina + bacha de apoyo en el lavadero): el cálculo tiene
            # un tipo por presupuesto, así que las de apoyo van como agujeros extra y el resto con su pegado.
            try:
                from app.modules.quote_engine.pileta_tipo import mezcla_piletas
                _mezcla = mezcla_piletas(_pileta_all_text)
                if _mezcla and inputs.get("pileta") in ("empotrada_cliente", "empotrada_johnson", "apoyo"):
                    if inputs.get("pileta") == "apoyo":
                        inputs["pileta"] = "empotrada_cliente"
                    inputs["pileta_qty"] = _mezcla["empotradas"]
                    inputs["pileta_apoyo_extra"] = _mezcla["apoyo"]
                    logging.info(f"[pileta-mezcla] {save_to_qid}: {_mezcla['empotradas']} con pegado + {_mezcla['apoyo']} de apoyo")
            except Exception as _e_mz:  # noqa: BLE001
                logging.warning(f"[pileta-mezcla] no se pudo evaluar: {_e_mz}")

            # Lo escrito en el plano escaneado ("Pileta de apoyo") cuenta como texto del pedido.
            try:
                from app.modules.quote_engine.pileta_tipo import notas_del_plano_text
                _nq = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                _pileta_all_text += " " + notas_del_plano_text(getattr(_nq, "quote_breakdown", None))
            except Exception as _e_np:  # noqa: BLE001
                logging.warning(f"[plan-notas] no se pudieron leer las notas del plano: {_e_np}")

            # ⛔ LITERAL RULE: if operator says "sin producto de pileta" / "sin pileta
            # producto" / "cliente trae la pileta" / "D'Angelo no provee la pileta"
            # → force pileta=empotrada_cliente, regardless of what the agent passed.
            # This prevents the calculator from adding a default QUADRA Q71A sink
            # when the operator explicitly said the product is NOT included.
            _no_product_phrases = [
                "sin producto de pileta", "sin producto pileta",
                "sin pileta producto", "sin pileta-producto",
                "cliente trae la pileta", "cliente trae pileta",
                "no provee la pileta", "no provee pileta",
                "d'angelo no provee", "dangelo no provee",
                "(sin producto", "pegadopileta mo",
                # Operator explicit removal phrases (mid-conversation edit)
                "sacar pileta el producto", "sacar el producto pileta",
                "sacar el producto de pileta", "sacar producto pileta",
                "sacar producto de pileta", "sacar la pileta producto",
                "quitar pileta producto", "quitar producto pileta",
                "eliminar pileta producto", "eliminar producto pileta",
                "remover producto pileta", "remover pileta producto",
                "sin la pileta producto", "sin pileta como producto",
                # PR #41 — frases "bare" (sin la palabra 'producto').
                # Antes estas quedaban solo en `removing_pileta` (que suprime
                # auto-preserve) pero NO forzaban empotrada_cliente → el
                # producto sink seguía apareciendo en el PDF.
                "sacar pileta", "quitar pileta", "sin pileta",
                "remover pileta", "eliminar pileta", "sacar la pileta",
                "quitar la pileta", "ya no lleva pileta",
            ]
            # Regla configurable (panel /configuracion → Defaults operativos):
            # "sin pileta" a secas puede significar (a) el cliente la trae: se
            # sigue cobrando el agujero/pegado [comportamiento histórico, default]
            # o (b) no hay pileta: no se cobra nada de pileta. Las frases que
            # nombran al *producto* ("sin producto de pileta", "cliente trae la
            # pileta") siempre significan (a).
            _BARE_NO_PILETA = (
                "sacar pileta", "quitar pileta", "sin pileta", "remover pileta",
                "eliminar pileta", "sacar la pileta", "quitar la pileta",
                "ya no lleva pileta",
            )
            _sin_pileta_total = False
            if (
                not bool(_cfg("defaults.sin_pileta_cobra_agujero", True))
                and any(p in _pileta_all_text for p in _BARE_NO_PILETA)
                and not any(
                    p in _pileta_all_text
                    for p in _no_product_phrases if p not in _BARE_NO_PILETA
                )
            ):
                _sin_pileta_total = True
                for _k in ("pileta", "pileta_sku", "pileta_qty", "pileta_integradas"):
                    inputs.pop(_k, None)
                logging.warning(
                    f"[sin-pileta] regla: sin agujero ni producto para {save_to_qid}"
                )
            elif not _integrada_confirmada and any(phrase in _pileta_all_text for phrase in _no_product_phrases):
                if inputs.get("pileta") != "empotrada_cliente":
                    logging.warning(
                        f"Forcing pileta=empotrada_cliente (operator said 'sin producto'). "
                        f"Was: {inputs.get('pileta')} for {save_to_qid}"
                    )
                    inputs["pileta"] = "empotrada_cliente"
                # Ensure no pileta_sku leaks through and triggers sink lookup
                inputs.pop("pileta_sku", None)

            # Con varios ambientes el operador contestó pileta/anafe de cada uno en el Paso 2: ese agregado
            # manda sobre lo que diga el modelo o el texto (cocina con pegado + baño de apoyo → los dos agujeros).
            try:
                from app.modules.quote_engine.context_requirements import (
                    servicios_confirmados, servicios_del_quote, aplicar_servicios_a_inputs,
                )
                _sq = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                _spa = ((_sq.quote_breakdown or {}).get("servicios_por_ambiente") if _sq is not None else None) or {}
                # Solo los ambientes que este presupuesto tiene (el de solo baño no paga el anafe de la cocina).
                _spa = servicios_del_quote(_spa, _sq.quote_breakdown if _sq is not None else None)
                if _spa:
                    try:
                        _servicios = servicios_confirmados(_sq.quote_breakdown)
                        # Cambió la pileta en Opciones: la cantidad es esa, salvo que en este mensaje hable de piletas.
                        _servicios["exacta"] = bool(_servicios.get("de_opciones")) and not any(
                            w in current_user_message.lower() for w in ("pileta", "bacha"))
                    except Exception as _e_serv:  # noqa: BLE001
                        # Sin los servicios que el operador contestó en el Paso 2 el importe sale incompleto (sin
                        # pileta, anafe o borde) y parece bueno: se corta con un error en vez de calcular igual.
                        logging.error(f"[servicios-por-ambiente] servicios_para_calculo falló: {_e_serv}", exc_info=True)
                        return {
                            "ok": False,
                            "error": ("⛔ No pude leer los servicios que el operador contestó en el Paso 2 (pileta, anafe, borde): "
                                      "no calculo con datos incompletos. Avisale al operador que revise el Paso 2 y reintente."),
                        }
                    # Si falla `aplicar_servicios_a_inputs` se sigue como siempre: el control de emisión compara el
                    # borrador con lo calculado y bloquea (tests/test_emision_bloqueada.py::test_x12_perdido_bloquea).
                    aplicar_servicios_a_inputs(inputs, _servicios, _spa)
                    if _servicios.get("hay_respuesta"):
                        _integrada_confirmada = es_integrada(_servicios.get("pileta")) or bool(_servicios.get("de_opciones"))
            except Exception as _e_spa:  # noqa: BLE001
                logging.warning(f"[servicios-por-ambiente] no se pudo aplicar: {_e_spa}")

            # ── MO list authority ──────────────────────────────────────────
            # If the operator explicitly listed the MO items (markers like
            # "listá cada línea como concepto separado") and did NOT mention
            # pileta/bacha/agujero anywhere in the brief, treat the list as
            # exhaustive: no pileta product, no anafe, no colocación.
            # This prevents Valentina from hallucinating "Agujero pileta apoyo"
            # or similar MO lines that the operator did not request.
            _mo_authority_markers = [
                "listá cada línea como concepto separado",
                "lista cada linea como concepto separado",
                "listá cada línea",
                "lista cada linea",
                "listá como concepto separado",
                "lista como concepto separado",
                "listá como concepto",
                "lista como concepto",
            ]
            _has_mo_authority = any(
                m in _pileta_all_text for m in _mo_authority_markers
            )
            if _has_mo_authority:
                # Words that signal an actual pileta is requested somewhere.
                _pileta_mentions = (
                    "pileta", "bacha", "agujero pileta",
                    "pegadopileta", "pegado pileta",
                )
                _anafe_mentions = ("anafe", "agujero anafe")
                _coloc_mentions = ("colocacion", "colocación", "colocar")
                _mentions_pileta = any(
                    w in _pileta_all_text for w in _pileta_mentions
                )
                _mentions_anafe = any(
                    w in _pileta_all_text for w in _anafe_mentions
                )
                _mentions_coloc = any(
                    w in _pileta_all_text for w in _coloc_mentions
                )
                if not _mentions_pileta and not _integrada_confirmada and inputs.get("pileta") != "empotrada_cliente":
                    logging.warning(
                        f"[mo-list-authority] Operator listed MO explicitly and "
                        f"did NOT mention pileta — forcing empotrada_cliente "
                        f"for {save_to_qid} (was: {inputs.get('pileta')})"
                    )
                    inputs["pileta"] = "empotrada_cliente"
                    inputs.pop("pileta_sku", None)
                    # PR #407 — flag de origen. El calculator usa esto para
                    # decidir si activar el fallback de pileta_qty desde
                    # mesadas (caso DYSCON: 32 mesadas → 32 piletas).
                    # Si la pileta la pasó el operador explícita, este flag
                    # NO se setea y el fallback no se activa — se respeta
                    # el `pileta_qty` del operador, incluso si es 1.
                    inputs["_pileta_inferred_by_guardrail"] = True
                if not _mentions_anafe and inputs.get("anafe"):
                    logging.warning(
                        f"[mo-list-authority] Operator listed MO explicitly and "
                        f"did NOT mention anafe — forcing anafe=False "
                        f"for {save_to_qid}"
                    )
                    inputs["anafe"] = False
                # Colocación: only suppress when the list looks exhaustive AND
                # operator didn't mention "sin colocación" explicitly (handled
                # elsewhere). If "colocación" word never appeared, assume the
                # list is complete and no colocación line was intended.
                if not _mentions_coloc and inputs.get("colocacion"):
                    logging.warning(
                        f"[mo-list-authority] Operator listed MO explicitly and "
                        f"did NOT mention colocación — forcing colocacion=False "
                        f"for {save_to_qid}"
                    )
                    inputs["colocacion"] = False

            # PR #413 — Brief guards: material variant + regrueso ml.
            # Comparar el brief del operador contra los `inputs` que armó
            # Sonnet, y forzar override + log ruidoso cuando difieren.
            # Caso DYSCON destapó dos clases de drift del LLM:
            #   1. Material variant: brief dice "Granito Gris Mara
            #      (NO Extra 2)" y Sonnet inyecta "Granito Gris Mara
            #      Fiamatado" (alucinación por descarte).
            #   2. Regrueso ml: brief dice "REGRUESO frente — 60.68ml"
            #      explícito y Sonnet directamente lo omite del input.
            #
            # ⚠️ Asimetría documentada: el guard de Gris Mara solo
            # actúa cuando el brief NO menciona variante. Caso inverso
            # (brief dice "Fiamatado" y Sonnet droppea a base) NO está
            # cubierto. Es deuda — ver test
            # `test_brief_has_variant_sonnet_drops_NOT_FIXED_doc_only`
            # que la documenta como xfail. Ampliar a bidireccional
            # cuando aparezca el caso real.

            # Guard 1: Gris Mara — si brief no especifica variante,
            # forzar `material="Granito Gris Mara"` para que el
            # override de PR #410 dispare en `_find_material` y caiga
            # en EXTRA 2 ESP (regla de negocio).
            _brief_variant = _brief_mentions_gris_mara_variant(_pileta_all_text)
            _input_material = (inputs.get("material") or "")
            _input_material_lower = _input_material.lower()
            if (
                "gris mara" in _input_material_lower
                and _brief_variant is None
                and ("fiamatado" in _input_material_lower or "leather" in _input_material_lower)
            ):
                logging.warning(
                    f"[brief-guard-material] Gris Mara variant override "
                    f"for {save_to_qid}: brief='Granito Gris Mara' (sin variante) "
                    f"| sonnet={_input_material!r} → forced 'Granito Gris Mara' "
                    f"(regla de negocio: solo EXTRA 2 ESP salvo pedido explícito)"
                )
                inputs["material"] = "Granito Gris Mara"

            # Guard 1b (bidireccional): el brief pide una variante (Leather / Fiamatado)
            # pegada al nombre del material y el pedido de Sonnet no la trae → forzarla.
            # Caso Dux 7219/7220: brief "Granito Negro Brasil Leather", Sonnet pasó
            # "GRANITO NEGRO BRASIL EXTRA" (otro SKU, ~10% más barato).
            try:
                from app.modules.quote_engine.calculator import _find_material as _fm_guard
                from app.modules.quote_engine.material_variant_guard import (
                    forced_material_variant as _forced_variant,
                )
                _forced_mat = _forced_variant(inputs.get("material"), _pileta_all_text, _fm_guard)
            except Exception as _e_vg:  # noqa: BLE001
                logging.warning(f"[brief-guard-variant] no se pudo evaluar: {_e_vg}")
                _forced_mat = None
            if _forced_mat:
                logging.warning(
                    f"[brief-guard-variant] variante forzada para {save_to_qid}: "
                    f"brief pide variante | sonnet={inputs.get('material')!r} → {_forced_mat!r}"
                )
                inputs["material"] = _forced_mat

            # Guard 1c: varios modelos de pileta en el brief ("17 O340L y 2 E50/18") → el código
            # arma la lista (sku + cantidad) contra el catálogo; el pegado cobra el total.
            try:
                from app.modules.agent.tools.catalog_tool import _load_catalog as _load_sinks
                from app.modules.quote_engine.pileta_modelos import extract_pileta_modelos
                _modelos_brief = extract_pileta_modelos(_pileta_all_text, _load_sinks("sinks"))
            except Exception as _e_pm:  # noqa: BLE001
                logging.warning(f"[brief-guard-pileta-modelos] no se pudo evaluar: {_e_pm}")
                _modelos_brief = []
            if _modelos_brief and not inputs.get("pileta_modelos"):
                logging.warning(
                    f"[brief-guard-pileta-modelos] {save_to_qid}: brief nombra {len(_modelos_brief)} "
                    f"modelos {_modelos_brief} | sonnet={inputs.get('pileta_sku')!r} x {inputs.get('pileta_qty')!r}"
                )
                inputs["pileta_modelos"] = _modelos_brief
                inputs["pileta"] = "empotrada_johnson"
                inputs["pileta_qty"] = sum(m["quantity"] for m in _modelos_brief)

            # Guard 1c-bis: «bacha de apoyo» sin otro tipo de pileta → solo agujero (no pegado).
            try:
                from app.modules.quote_engine.pileta_tipo import forced_pileta_tipo
                if forced_pileta_tipo(_pileta_all_text) == "apoyo" and inputs.get("pileta") != "apoyo" and not _integrada_confirmada:
                    logging.warning(
                        f"[brief-guard-pileta-tipo] {save_to_qid}: brief dice pileta de apoyo | "
                        f"sonnet={inputs.get('pileta')!r} sku={inputs.get('pileta_sku')!r}"
                    )
                    inputs["pileta"] = "apoyo"
                    inputs.pop("pileta_sku", None)
                    inputs["pileta_qty"] = inputs.get("pileta_qty") or 1
            except Exception as _e_pt:  # noqa: BLE001
                logging.warning(f"[brief-guard-pileta-tipo] no se pudo evaluar: {_e_pt}")

            # Guard 1d: presupuesto de texto con varios materiales → el cálculo usa el despiece
            # confirmado y su material (el modelo, con 3 materiales en el brief, calculó con el último).
            try:
                from app.modules.agent.router import _extract_calc_pieces_from_dual_read as _card_pieces
                from app.modules.quote_engine.multi_material_guard import enforce_text_card
                _mm_q = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                _mm_notes = enforce_text_card(
                    inputs,
                    ((_mm_q.quote_breakdown or {}).get("dual_read_result") if _mm_q else None),
                    (_mm_q.material if _mm_q else None),
                    _card_pieces,
                    bd=(_mm_q.quote_breakdown if _mm_q else None),
                )
                if _mm_notes:
                    logging.warning(f"[brief-guard-multi-material] {save_to_qid}: " + " | ".join(_mm_notes))
            except Exception as _e_mm:  # noqa: BLE001
                logging.warning(f"[brief-guard-multi-material] no se pudo evaluar: {_e_mm}")

            # Guard 1d-bis: servicios que el plano pide por escrito (buña, agujero de apoyo en baños,
            # faldón recto): los arma el código desde las notas del plano, no el modelo.
            try:
                from app.modules.quote_engine.notas_servicios import servicios_desde_notas
                _ns_q = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                _ns_dual = ((_ns_q.quote_breakdown or {}).get("dual_read_result") if _ns_q else None) or {}
                _ns = servicios_desde_notas(_ns_dual.get("notas_texto_plano") or _ns_dual.get("notas_del_plano"), _ns_dual)
                from app.modules.quote_engine.notas_servicios import ajustar_apoyo_con_respuestas
                ajustar_apoyo_con_respuestas(
                    _ns, inputs, ((_ns_q.quote_breakdown or {}).get("servicios_por_ambiente") if _ns_q else None))
                if _ns:
                    logging.warning(f"[brief-guard-notas-servicios] {save_to_qid}: {_ns}")
                    for _k, _v in _ns.items():
                        inputs[_k] = _v
                    if _ns.get("buna") or _ns.get("faldon_recto"):
                        inputs["frentin"] = inputs.get("frentin", True)
            except Exception as _e_ns:  # noqa: BLE001
                logging.warning(f"[brief-guard-notas-servicios] no se pudo evaluar: {_e_ns}")

            # Guard 1e: skip_flete solo si el operador dijo que el cliente retira / sin flete.
            try:
                from app.modules.quote_engine.flete_authority import authorize_skip_flete
                _skip, _skip_msg = authorize_skip_flete(inputs.get("skip_flete"), _pileta_all_text)
                if inputs.get("skip_flete") and not _skip:
                    logging.warning(f"[brief-guard-flete] {save_to_qid}: skip_flete descartado ({_skip_msg})")
                    inputs["skip_flete"] = False
            except Exception as _e_fl:  # noqa: BLE001
                logging.warning(f"[brief-guard-flete] no se pudo evaluar: {_e_fl}")

            # Guard 1f: obra con varios materiales → el flete se cobra una sola vez, en el presupuesto
            # principal. Los demás lo dicen en una nota (config flete.una_vez_por_obra, default sí).
            try:
                if _cfg("flete.una_vez_por_obra", True) and not inputs.get("skip_flete"):
                    _fl_q = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                    # Alternativas («en A o en B»): el cliente elige UNA, así que cada una lleva SU flete
                    # (la tarjeta lo marca con flete_en_principal=False).
                    _fl_dr = ((_fl_q.quote_breakdown or {}).get("dual_read_result") or {}) if _fl_q is not None else {}
                    if (
                        _fl_q is not None and _fl_q.parent_quote_id and _fl_q.quote_kind == "obra_material"
                        and _fl_dr.get("flete_en_principal", True)
                    ):
                        inputs["skip_flete"] = True
                        logging.info(f"[brief-guard-flete-obra] {save_to_qid}: flete cobrado en el presupuesto principal")
            except Exception as _e_fo:  # noqa: BLE001
                logging.warning(f"[brief-guard-flete-obra] no se pudo evaluar: {_e_fo}")

            # Guard 1g: el plazo es de TALLER, no del cliente: «30 días desde la toma de medidas» (config
            # delivery_days). Lo que el brief diga («Plazo: 2 semanas») no manda; solo manda lo que el operador
            # corrigió a mano en el Paso 2 (queda en quote_breakdown.plazo).
            try:
                _pz_q = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                _pz_bd = (_pz_q.quote_breakdown or {}) if _pz_q is not None else {}
                _plazo_taller = str(_pz_bd.get("plazo") or "").strip() or _plazo_defecto()
                if str(inputs.get("plazo") or "").strip() != _plazo_taller:
                    logging.warning(
                        f"[brief-guard-plazo] {save_to_qid}: taller={_plazo_taller!r} | sonnet={inputs.get('plazo')!r}"
                    )
                    inputs["plazo"] = _plazo_taller
            except Exception as _e_pz:  # noqa: BLE001
                logging.warning(f"[brief-guard-plazo] no se pudo evaluar: {_e_pz}")

            # Guard 2: Regrueso — comparar brief vs input.
            # Reglas (siguiendo feedback del review):
            #   a) Brief tiene N + Sonnet pasó N → ✓ no-op.
            #   b) Brief tiene N + Sonnet pasó M ≠ N → override + warning
            #      (alucinación de número).
            #   c) Brief tiene N + Sonnet no pasó nada → inyectar.
            #   d) Brief sin regrueso + Sonnet pasó algo → respetar
            #      (lo infirió de otro lado, no es nuestra pelea).
            #   e) Brief con "a definir" / >1 match / qualitative_only →
            #      NO inyectar (mejor falla ruidoso que dato silencioso mal).
            _brief_regrueso_ml, _brief_regrueso_reason = (
                _extract_regrueso_ml_from_brief(_pileta_all_text)
            )
            _input_regrueso = bool(inputs.get("regrueso"))
            _input_regrueso_ml = inputs.get("regrueso_ml") or 0
            try:
                _input_regrueso_ml = float(_input_regrueso_ml)
            except (TypeError, ValueError):
                _input_regrueso_ml = 0.0

            if _brief_regrueso_reason == "ok" and _brief_regrueso_ml is not None:
                # Casos a/b/c — brief explícito.
                if not _input_regrueso or _input_regrueso_ml <= 0:
                    # Caso (c): Sonnet omitió.
                    logging.warning(
                        f"[brief-guard-regrueso] auto-inyectado para {save_to_qid}: "
                        f"brief={_brief_regrueso_ml}ml | sonnet=None → "
                        f"forced regrueso=True regrueso_ml={_brief_regrueso_ml}"
                    )
                    inputs["regrueso"] = True
                    inputs["regrueso_ml"] = _brief_regrueso_ml
                elif abs(_input_regrueso_ml - _brief_regrueso_ml) > 0.01:
                    # Caso (b): alucinación. Override.
                    logging.warning(
                        f"[brief-guard-regrueso] HALLUCINATION override "
                        f"for {save_to_qid}: brief={_brief_regrueso_ml}ml "
                        f"| sonnet={_input_regrueso_ml}ml → forced "
                        f"{_brief_regrueso_ml}ml. Sonnet inventó un número "
                        f"distinto al del brief — auditar por qué."
                    )
                    inputs["regrueso_ml"] = _brief_regrueso_ml
                # else: caso (a) — no-op silencioso (match perfecto).
            elif _brief_regrueso_reason in ("multiple_matches", "aborted_a_definir", "qualitative_only"):
                # Caso (e): no inyectar, log ruidoso.
                logging.warning(
                    f"[brief-guard-regrueso] NO override for {save_to_qid}: "
                    f"brief tiene regrueso pero ambiguo (reason={_brief_regrueso_reason}). "
                    f"Sonnet pasó regrueso={_input_regrueso} ml={_input_regrueso_ml}. "
                    f"Operador debe consolidar o pasarlo explícito."
                )
            # Caso (d) `not_found`: brief sin regrueso → respetar lo
            # que pasó Sonnet (silencioso, sin warning — es el path normal).

            _neg_modo = get_ai_config().get("operator_negation_mode", "off")
            _textos_op = _textos_op_lista(conversation_history, current_user_message)
            _pileta_negada = _neg_modo == "enforce" and pileta_negada(_textos_op)
            if not inputs.get("pileta") and not _sin_pileta_total and not _pileta_negada:
                # 2. Keyword fallback: scan conversation for pileta/bacha mentions
                if any(kw in _pileta_all_text for kw in ["bacha", "pileta", "cotizar bacha", "con bacha",
                                                  "compra la bacha", "compra bacha", "compra pileta",
                                                  "la compra en", "la pide"]):
                    inputs["pileta"] = "empotrada_johnson"
                    logging.warning(f"Auto-injected pileta=empotrada_johnson from conversation keywords for {save_to_qid}")
                    if _neg_modo == "shadow" and pileta_negada(_textos_op):
                        logging.warning(f"[negaciones-sombra] el operador negó la pileta y el fallback la inyectó para {save_to_qid}")

            # ── skip_flete: detect "retiro en fábrica" / "lo busco yo" ──
            if not inputs.get("skip_flete"):
                _all_user_text = current_user_message.lower()
                if conversation_history:
                    for msg in conversation_history:
                        if msg.get("role") == "user":
                            c = msg.get("content", "")
                            if isinstance(c, str):
                                _all_user_text += " " + c.lower()
                            elif isinstance(c, list):
                                for blk in c:
                                    if isinstance(blk, dict) and blk.get("type") == "text":
                                        _all_user_text += " " + blk.get("text", "").lower()
                # PR #41 — incluir frases de EDICIÓN ('sacar/quitar/remover
                # flete', 'ya no lleva flete') además de las iniciales.
                # Antes 'sacar flete' (frase natural) no matcheaba y el flete
                # re-aparecía silenciosamente al recalcular.
                from app.modules.quote_engine.skip_flete_text import should_skip_flete

                if should_skip_flete(_all_user_text):
                    inputs["skip_flete"] = True
                    logging.info(f"Auto-set skip_flete=True from conversation keywords for {save_to_qid}")

            # ── Flete qty override: detect explicit count in operator message ──
            # Patterns: "× 5 fletes", "x 5 fletes", "5 fletes", "flete × 5",
            #           "5 viajes", "flete × 3", "× 1 UNO SOLO", "un flete", etc.
            # Only override if the agent didn't already pass flete_qty.
            if not inputs.get("flete_qty"):
                _all_op_text = ""
                if conversation_history:
                    for _m in conversation_history:
                        if _m.get("role") == "user":
                            _c = _m.get("content", "")
                            if isinstance(_c, str):
                                _all_op_text += " " + _c
                            elif isinstance(_c, list):
                                for _b in _c:
                                    if isinstance(_b, dict) and _b.get("type") == "text":
                                        _all_op_text += " " + _b.get("text", "")
                _all_op_text += " " + (current_user_message or "")
                from app.modules.quote_engine.flete_authority import fletes_en_texto
                _fqty = fletes_en_texto(_all_op_text)
                if _fqty:
                    inputs["flete_qty"] = _fqty
                    logging.info(f"Auto-set flete_qty={_fqty} from operator message for {save_to_qid}")

            # ── Discount override: "Descuento N% sobre material" ─────────
            # Parse explicit material discounts from the operator brief.
            # Auto-18%-edificio only triggers when m²>=15 in the calculator;
            # smaller edificio jobs (e.g. patas x8 with 5.6m²) would lose the
            # discount even when the operator declared it literally. This
            # block honors "Descuento 18%" regardless of m².
            # Similarly captures "5% sobre MO" for mo_discount_pct.
            # ── Autoridad del descuento: lo decide el operador, no el LLM ──
            # Un discount_pct/mo_discount_pct del LLM solo vale si ese % figura
            # en lo que escribió el operador (o ya estaba en el cálculo
            # guardado). "Sacá el descuento" lo anula y no se reinyecta.
            from app.modules.agent.discount_authority import authorize_discounts
            _persisted_pcts: set[float] = set()
            _prior_quote = None
            try:
                _prior_quote = (await db.execute(
                    select(Quote).where(Quote.id == save_to_qid)
                )).scalar_one_or_none()
                if _prior_quote and isinstance(_prior_quote.quote_breakdown, dict):
                    for _k in ("discount_pct", "mo_discount_pct"):
                        _v = _prior_quote.quote_breakdown.get(_k)
                        if isinstance(_v, (int, float)) and _v > 0:
                            _persisted_pcts.add(float(_v))
            except Exception as _pe:
                logging.warning(f"[discount-authority] no pude leer breakdown previo: {_pe}")
            _disc_decision = authorize_discounts(
                inputs.get("discount_pct"),
                inputs.get("mo_discount_pct"),
                _operator_text(conversation_history, current_user_message),
                current_user_message,
                _persisted_pcts,
            )
            if (
                _disc_decision.removed
                or _disc_decision.rejected
                or inputs.get("discount_pct")
                or inputs.get("mo_discount_pct")
            ):
                for _k in ("discount_pct", "mo_discount_pct"):
                    _val = getattr(_disc_decision, _k)
                    if _val:
                        inputs[_k] = _val
                    else:
                        inputs.pop(_k, None)
                if _disc_decision.rejected or _disc_decision.removed:
                    logging.warning(
                        f"[discount-authority] {save_to_qid}: rechazados="
                        f"{_disc_decision.rejected} removed={_disc_decision.removed}"
                    )

            # El modelo repite el descuento que pusieron las reglas: no es un pedido del operador.
            from app.modules.agent.discount_authority import stated_percentages
            from app.modules.quote_engine.recalc_options import descuento_automatico
            _pbd = (_prior_quote.quote_breakdown if _prior_quote else None) or {}
            if (
                descuento_automatico(_pbd) and inputs.get("discount_pct") == _pbd["discount_pct"]
                and float(_pbd["discount_pct"]) not in stated_percentages(
                    _operator_text(conversation_history, current_user_message))
            ):
                inputs.pop("discount_pct")

            # ── Autoridad de is_edificio: lo decide el operador, no el LLM ──
            from app.modules.agent.edificio_authority import authorize_is_edificio
            _auth_warnings: list[str] = list(_disc_decision.warnings())
            try:
                _persisted_edif = bool(
                    _prior_quote
                    and (
                        _prior_quote.is_building
                        or (
                            isinstance(_prior_quote.quote_breakdown, dict)
                            and _prior_quote.quote_breakdown.get("is_edificio")
                        )
                    )
                )
            except Exception:
                _persisted_edif = False
            _edif_value, _edif_warning = authorize_is_edificio(
                inputs.get("is_edificio"),
                _operator_text(conversation_history, current_user_message),
                _persisted_edif,
            )
            if bool(inputs.get("is_edificio")) != _edif_value:
                logging.warning(
                    f"[edificio-authority] {save_to_qid}: LLM is_edificio="
                    f"{inputs.get('is_edificio')} → {_edif_value}"
                )
            inputs["is_edificio"] = _edif_value
            if _edif_warning:
                _auth_warnings.append(_edif_warning)

            # 18 % de edificio sobre el TOTAL de la obra (suma de materiales):
            # el calculador recibe los m² de los otros materiales ya cotizados.
            _other_edif: list[dict] = []
            if _edif_value:
                _other_edif = _other_edificio_calcs(
                    _prior_quote.quote_breakdown if _prior_quote else None,
                    inputs.get("material") or "",
                )
                inputs["edificio_otros_m2"] = round(
                    sum(float(c.get("material_m2") or 0) for c in _other_edif), 2
                )
            else:
                inputs.pop("edificio_otros_m2", None)

            if not _disc_decision.removed and (
                not inputs.get("discount_pct") or not inputs.get("mo_discount_pct")
            ):
                _disc_text = ""
                if conversation_history:
                    for _m in conversation_history:
                        if _m.get("role") == "user":
                            _c = _m.get("content", "")
                            if isinstance(_c, str):
                                _disc_text += " " + _c
                            elif isinstance(_c, list):
                                for _b in _c:
                                    if isinstance(_b, dict) and _b.get("type") == "text":
                                        _disc_text += " " + _b.get("text", "")
                _disc_text += " " + (current_user_message or "")
                import re as _re_disc

                # Material discount — "Descuento 18% sobre material",
                # "18% de descuento sobre material", "descuento edificio 18%"
                if not inputs.get("discount_pct"):
                    _mat_patterns = [
                        r'descuento[^\n.]{0,30}?(\d{1,2})\s*%[^\n.]{0,30}?(?:sobre\s+)?material',
                        r'(\d{1,2})\s*%[^\n.]{0,30}?(?:de\s+)?descuento[^\n.]{0,30}?(?:sobre\s+)?material',
                        r'(\d{1,2})\s*%\s+sobre\s+(?:total\s+)?material',
                        r'descuento\s+edificio\s+(\d{1,2})\s*%',
                    ]
                    for _pat in _mat_patterns:
                        _m_disc = _re_disc.search(_pat, _disc_text, _re_disc.IGNORECASE)
                        if _m_disc:
                            try:
                                _pct = int(_m_disc.group(1))
                                if 1 <= _pct <= 50:
                                    inputs["discount_pct"] = _pct
                                    logging.info(
                                        f"Auto-set discount_pct={_pct} from operator text "
                                        f"for {save_to_qid} (pattern='{_pat}', "
                                        f"match='{_m_disc.group(0)[:60]}...')"
                                    )
                                    break
                            except ValueError:
                                continue

                # MO discount — "5% sobre MO", "descuento 5% sobre mano de obra",
                # y también "sobre PEGADOPILETA" / "sobre pileta" / "sobre pegado
                # pileta" / "sobre subtotal PEGADOPILETA" (scope invariante: el
                # descuento SIEMPRE aplica a todo MO excepto flete, sin importar
                # cómo lo enuncie el operador — ver rules/quote-process-buildings.md).
                if not inputs.get("mo_discount_pct"):
                    _mo_patterns = [
                        r'(\d{1,2})\s*%\s+sobre\s+(?:la\s+)?(?:mo\b|mano\s+de\s+obra)',
                        r'descuento[^\n.]{0,30}?(\d{1,2})\s*%[^\n.]{0,30}?(?:mo\b|mano\s+de\s+obra)',
                        r'(\d{1,2})\s*%\s+sobre\s+(?:subtotal\s+)?(?:el\s+)?pegadopileta',
                        r'(\d{1,2})\s*%\s+sobre\s+(?:subtotal\s+)?(?:el\s+)?pegado\s+pileta',
                        r'descuento[^\n.]{0,40}?(\d{1,2})\s*%[^\n.]{0,40}?pegadopileta',
                        r'descuento[^\n.]{0,40}?(\d{1,2})\s*%[^\n.]{0,40}?pegado\s+pileta',
                    ]
                    for _pat in _mo_patterns:
                        _m_mo = _re_disc.search(_pat, _disc_text, _re_disc.IGNORECASE)
                        if _m_mo:
                            try:
                                _pct_mo = int(_m_mo.group(1))
                                if 1 <= _pct_mo <= 50:
                                    inputs["mo_discount_pct"] = _pct_mo
                                    logging.info(
                                        f"Auto-set mo_discount_pct={_pct_mo} from "
                                        f"operator text for {save_to_qid} "
                                        f"(pattern='{_pat}', match='{_m_mo.group(0)[:60]}...')"
                                    )
                                    break
                            except ValueError:
                                continue

            # ── Agujero de toma corriente — operator-declared qty ──────────
            # Caso DINALE 14/04/2026: brief dice "Agujero de toma × 1 unidad"
            # pero el calculator solo detectaba toma via heurística de zócalo
            # alto/revestimiento. Sin override explícito, el ítem se dropeaba.
            if not inputs.get("tomas_qty"):
                import re as _re_toma
                _toma_text = _disc_text if '_disc_text' in dir() else ""
                if not _toma_text and conversation_history:
                    for _m in conversation_history:
                        if _m.get("role") == "user":
                            _c = _m.get("content", "")
                            if isinstance(_c, str):
                                _toma_text += " " + _c
                            elif isinstance(_c, list):
                                for _b in _c:
                                    if isinstance(_b, dict) and _b.get("type") == "text":
                                        _toma_text += " " + _b.get("text", "")
                    _toma_text += " " + (current_user_message or "")
                _toma_patterns = [
                    r'agujero\s+(?:de\s+)?toma(?:s)?\s*(?:de\s+corriente)?[^\n]{0,30}?[×x]\s*(\d{1,2})',
                    r'agujero\s+(?:de\s+)?toma(?:s)?\s*(?:de\s+corriente)?[^\n]{0,30}?(\d{1,2})\s+unidad',
                    r'(\d{1,2})\s+agujero(?:s)?\s+(?:de\s+)?toma',
                ]
                for _pat in _toma_patterns:
                    _m_toma = _re_toma.search(_pat, _toma_text, _re_toma.IGNORECASE)
                    if _m_toma:
                        try:
                            _qty_toma = int(_m_toma.group(1))
                            if 1 <= _qty_toma <= 50:
                                inputs["tomas_qty"] = _qty_toma
                                logging.info(
                                    f"Auto-set tomas_qty={_qty_toma} from operator "
                                    f"text for {save_to_qid} "
                                    f"(match='{_m_toma.group(0)[:60]}...')"
                                )
                                break
                        except ValueError:
                            continue

            # ── Paso 1 ↔ Paso 2 consistency guardrail ──
            # Two layers:
            #   A) paso1_pieces persisted by list_pieces (residencial — list_pieces siempre se llama)
            #   B) operator_declared_m2 parseado del texto del operador (edificios — list_pieces deshabilitado)
            try:
                _gq = await db.execute(select(Quote).where(Quote.id == save_to_qid))
                _gquote = _gq.scalar_one_or_none()
                if _gquote:
                    _gbd = _gquote.quote_breakdown or {}

                    # PR #25 — detectar si hay plano adjunto en el contexto.
                    # Cuando hay plano, residencial (is_edificio=False) NO
                    # permite m2_override: se debe reconstruir desde medidas.
                    _has_plan_ctx = bool(
                        _gbd.get("has_plan")
                        or _gbd.get("plan_read")
                        or (_gquote.source_files and any(
                            (sf.get("filename") or "").lower().endswith(
                                (".pdf", ".jpg", ".jpeg", ".png", ".webp")
                            )
                            for sf in (_gquote.source_files or [])
                            if isinstance(sf, dict)
                        ))
                    )
                    _is_edif_ctx = bool(inputs.get("is_edificio"))
                    if _has_plan_ctx and not _is_edif_ctx:
                        _override_pieces = [
                            (p.get("description") or "?")
                            for p in inputs.get("pieces", [])
                            if p.get("m2_override") is not None
                        ]
                        if _override_pieces:
                            return {
                                "ok": False,
                                "error": (
                                    "⛔ m2_override está prohibido en presupuestos "
                                    "residenciales con plano adjunto. El m² debe "
                                    "reconstruirse desde las medidas del plano "
                                    "(largo × prof por cada pieza, zócalos como "
                                    "ml × alto). Piezas con override: "
                                    + ", ".join(_override_pieces)
                                ),
                            }

                    # Calculate m2 of what Claude is trying to pass now.
                    # If a piece declares m2_override (operator's Planilla de
                    # Cómputo), that value takes precedence over largo×prof —
                    # matches calculator.calculate_m2 semantics so the
                    # guardrail does not flag override-based quotes.
                    _current_m2 = 0
                    _uses_override = False
                    for _p in inputs.get("pieces", []):
                        _pq = _p.get("quantity", 1) or 1
                        _ovr = _p.get("m2_override")
                        if _ovr is not None:
                            try:
                                _ovr_val = float(_ovr)
                            except (TypeError, ValueError):
                                _ovr_val = 0
                            if _ovr_val > 0:
                                _current_m2 += _ovr_val * _pq
                                _uses_override = True
                                continue
                        _pl = _p.get("largo", 0) or 0
                        _pp = _p.get("prof", 0) or _p.get("dim2", 0) or _p.get("alto", 0) or 0
                        _current_m2 += _pl * _pp * _pq

                    # Layer A: residencial (list_pieces persisted)
                    _paso1_pieces = _gbd.get("paso1_pieces")
                    _paso1_m2 = _gbd.get("paso1_total_m2") or 0
                    if _paso1_pieces:
                        _diff_m2 = abs(_current_m2 - _paso1_m2)
                        _diff_count = abs(len(inputs.get("pieces", [])) - len(_paso1_pieces))
                        # PR #25 — tolerancia ajustada a max(0.05 m², 2% del
                        # declarado). Antes 0.5 absolutos era demasiado laxo:
                        # un 2.50 vs 2.00 pasaba sin flag.
                        _a_tol = max(0.05, (_paso1_m2 or 1) * 0.02)
                        if _diff_m2 > _a_tol or _diff_count > 0:
                            logging.error(
                                f"[guardrail-A] PASO1↔PASO2 mismatch for {save_to_qid}: "
                                f"paso1={len(_paso1_pieces)}p/{_paso1_m2:.2f}m² "
                                f"vs paso2={len(inputs.get('pieces', []))}p/{_current_m2:.2f}m² "
                                f"(tol={_a_tol:.3f}). OVERRIDING with paso1 pieces."
                            )
                            inputs["pieces"] = _paso1_pieces

                    # Layer B: edificios — parse operator text for declared m²
                    # Examples: "TOTAL MATERIAL: 66.57 m²", "Total: 74.10 m²", "Subtotal: 58.66 m²"
                    import re as _re_m2op
                    _op_text = ""
                    if conversation_history:
                        for _m in conversation_history:
                            if _m.get("role") == "user":
                                _c = _m.get("content", "")
                                if isinstance(_c, str):
                                    _op_text += " " + _c
                                elif isinstance(_c, list):
                                    for _b in _c:
                                        if isinstance(_b, dict) and _b.get("type") == "text":
                                            _op_text += " " + _b.get("text", "")
                    _op_text += " " + (current_user_message or "")

                    _total_patterns = [
                        r'total\s+material[:\s]+([\d.,]+)\s*m[²2]',
                        r'material\s+total[:\s]+([\d.,]+)\s*m[²2]',
                        r'total[:\s]+([\d.,]+)\s*m[²2]',
                    ]
                    _declared_m2 = None
                    for _pat in _total_patterns:
                        _m = _re_m2op.search(_pat, _op_text, _re_m2op.IGNORECASE)
                        if _m:
                            try:
                                _declared_m2 = float(_m.group(1).replace(".", "").replace(",", ".")
                                                     if _m.group(1).count(",") == 1 and _m.group(1).count(".") > 1
                                                     else _m.group(1).replace(",", "."))
                                break
                            except ValueError:
                                continue

                    if _declared_m2 and _declared_m2 > 1:
                        _diff_op = abs(_current_m2 - _declared_m2)
                        _diff_pct = _diff_op / _declared_m2
                        # Abort only on significant mismatch (>10% or >2m²)
                        if _diff_pct > 0.10 and _diff_op > 2.0:
                            logging.error(
                                f"[guardrail-B] Operator declared {_declared_m2:.2f} m² but agent is "
                                f"passing {_current_m2:.2f} m² ({_diff_pct*100:.0f}% diff). ABORTING calculate_quote."
                            )
                            # Return error to agent so it re-reads the message
                            return {
                                "ok": False,
                                "error": (
                                    f"⛔ El despiece que pasaste a calculate_quote ({_current_m2:.2f} m²) "
                                    f"NO coincide con el total declarado por el operador ({_declared_m2:.2f} m²). "
                                    "Re-leer el mensaje ORIGINAL del operador (NO los ejemplos) y pasar "
                                    "EXACTAMENTE las piezas listadas ahí. En edificio son múltiples tipologías "
                                    "(DC-02 × 2, DC-03 × 6, etc.), NO inventes datos residenciales."
                                ),
                                "_guardrail_aborted": True,
                                "_current_m2": _current_m2,
                                "_declared_m2": _declared_m2,
                            }
            except Exception as e:
                logging.warning(f"[guardrail] paso1↔paso2 check failed: {e}")

            _neg_modo_calc = get_ai_config().get("operator_negation_mode", "off")
            if _neg_modo_calc == "enforce":
                _cambios_neg = aplicar_negaciones(inputs, _textos_op_lista(conversation_history, current_user_message))
                if _cambios_neg:
                    logging.warning(f"[negaciones] el operador negó {_cambios_neg} para {save_to_qid}: se fuerzan a falso")
            elif _neg_modo_calc == "shadow":
                _cambios_neg = simular_negaciones(inputs, _textos_op_lista(conversation_history, current_user_message))
                if _cambios_neg:
                    logging.warning(f"[negaciones-sombra] el operador negó {_cambios_neg} para {save_to_qid}: se habrían forzado a falso")
            calc_result = calculate_quote(inputs)
            # Lo que el operador sacó no vuelve solo (antes de armar el texto del Paso 2 y de guardar).
            if calc_result.get("ok"):
                from app.modules.quote_engine import mo_quitados as _mq
                _mq_q = (await db.execute(select(Quote).where(Quote.id == save_to_qid))).scalar_one_or_none()
                _mq_bd = (_mq_q.quote_breakdown if _mq_q else None) or {}
                _mq.respetar(calc_result, _mq_q, _mq_bd,
                             _mq.pedidos_de_nuevo(current_user_message, _mq_bd.get(_mq.CLAVE) or {}))
                from app.modules.quote_engine.calc_edit import renglones_eliminados, volver_a_eliminar
                _de_nuevo = _mq.pedidos_de_nuevo(
                    current_user_message, [*renglones_eliminados(_mq_bd), "pileta"])
                if any("pileta" in c for c in _de_nuevo):
                    _de_nuevo.add("pileta")  # el producto y el agujero vuelven juntos
                volver_a_eliminar(calc_result, _mq_bd, _de_nuevo)
            if calc_result.get("ok") and calc_result.get("is_edificio") and _other_edif:
                # Este material hizo que la obra pase el umbral: los otros que
                # se cotizaron antes sin descuento quedaron desactualizados.
                _bpct_cfg = _cfg("discount.building_percentage", 18)
                if calc_result.get("edificio_descuento"):
                    for _oc in _other_edif:
                        # (los cálculos viejos guardaban el 18 % como discount_pct)
                        if not _oc.get("edificio_descuento") and _oc.get("discount_pct") != _bpct_cfg:
                            _auth_warnings.append(
                                f"La obra suma {calc_result.get('edificio_total_m2')} m² y pasa el umbral del "
                                f"descuento de edificio: recalculá {_oc.get('material_name')} para que lo lleve."
                            )
            if _auth_warnings and calc_result.get("ok"):
                calc_result.setdefault("warnings", []).extend(_auth_warnings)

            # PR #418 — observabilidad: log estructurado del par
            # (material_m2, piece_details) tal como queda al salir del
            # calculator. No toca lógica. Sirve para diagnosticar drift
            # contra `_check_piece_m2` (validador) sin pedirle al
            # operador un dump del breakdown desde Railway.
            try:
                from app.modules.quote_engine.audit import log_m2_audit
                if calc_result.get("ok"):
                    log_m2_audit(
                        quote_id=save_to_qid,
                        source="calculator",
                        material_m2=calc_result.get("material_m2"),
                        piece_details=calc_result.get("piece_details"),
                    )
            except Exception as _audit_err:
                # La observabilidad NUNCA rompe el flow. Si el helper
                # falla por shape inesperado, seguimos.
                logging.debug(f"[m2-audit] post-calculate log skipped: {_audit_err}")

            # ── Surface variant negations from the brief (PR #10) ──────────
            # El LLM normaliza el material name antes de pasarlo a
            # calculate_quote, por lo que `_find_material` no ve frases como
            # "NO Extra 2" / "sin Fiamatado" del brief original. Detectamos
            # acá esas negaciones desde el conversation_history y, si la
            # variante devuelta coincide con la que el operador negó,
            # agregamos un warning visible al render del Paso 2.
            if calc_result.get("ok"):
                _neg_text = (current_user_message or "").lower()
                if conversation_history:
                    for _m in conversation_history:
                        if _m.get("role") == "user":
                            _c = _m.get("content", "")
                            if isinstance(_c, str):
                                _neg_text += " " + _c.lower()
                            elif isinstance(_c, list):
                                for _b in _c:
                                    if isinstance(_b, dict) and _b.get("type") == "text":
                                        _neg_text += " " + _b.get("text", "").lower()
                import re as _re_neg
                _neg_patterns = [
                    (r'\bno\s+extra\s*2\b', "extra 2"),
                    (r'\bsin\s+extra\s*2\b', "extra 2"),
                    (r'\b(?:no|sin)\s+fiamatado\b', "fiamatado"),
                    (r'\b(?:no|sin)\s+flameado\b', "flameado"),
                    (r'\b(?:no|sin)\s+leather\b', "leather"),
                    (r'\b(?:no|sin)\s+pulido\b', "pulido"),
                ]
                _matched_name_lower = (calc_result.get("material_name") or "").lower()

                def _has_affirmative_mention(kw: str, text: str) -> bool:
                    """¿El kw aparece al menos una vez en `text` sin estar
                    inmediatamente precedido por 'no ' o 'sin '?

                    Maneja variantes multi-palabra (ej: "extra 2") y caracteres
                    no-palabra alrededor (dash, guión, punto, paréntesis).
                    Ejemplos que retornan True:
                      - "GRANITO GRIS MARA EXTRA 2 ESP"
                      - "granito gris mara - 20mm extra 2 esp"
                      - "mara (extra 2) 20mm"
                    Ejemplos que retornan False:
                      - "mara sin extra 2, quiero fiamatado"
                      - "NO Extra 2" (único match, todo negado)
                    """
                    kw_escaped = _re_neg.escape(kw).replace(r'\ ', r'\s+')
                    # Match con word boundary flexible: cualquier char no-palabra
                    # antes/después (incluye inicio/fin de string).
                    kw_regex = r'(?<![A-Za-z0-9])' + kw_escaped + r'(?![A-Za-z0-9])'
                    for _m in _re_neg.finditer(kw_regex, text):
                        _start = _m.start()
                        # Mirar los ~6 chars antes: si hay "no " o "sin " justo
                        # antes del kw, esa ocurrencia es negada. Si al menos una
                        # ocurrencia NO está negada → afirmativa → True.
                        _prefix = text[max(0, _start - 6):_start]
                        if not _re_neg.search(r'\b(no|sin)\s+$', _prefix):
                            return True
                    return False

                for _pat, _kw in _neg_patterns:
                    if not _re_neg.search(_pat, _neg_text):
                        continue
                    if _kw not in _matched_name_lower:
                        continue
                    # PR #47 — suprimir falso positivo: si el operador menciona
                    # el kw afirmativamente en algún lado del brief, claramente
                    # quiere esa variante. Casos cubiertos:
                    #   - "GRANITO GRIS MARA EXTRA 2 ESP" → afirmativo
                    #   - "mara - 20mm - extra 2 esp" → afirmativo (dashes OK)
                    #   - "no dejar extra 2 mm pero SI Extra 2 ESP" → afirmativo
                    # Casos que siguen firing:
                    #   - "Mara, NO Extra 2, quiero fiamatado" → todas negadas
                    if _has_affirmative_mention(_kw, _neg_text):
                        logging.info(
                            f"[variant-negated-agent] SUPPRESSED: '{_kw}' "
                            f"aparece afirmativamente en brief → operador "
                            f"pidió esta variante explícito, no es negada."
                        )
                        break
                    _w = (
                        f"⚠️ VARIANT NEGADA: el operador escribió "
                        f"'{_kw}' en el brief negándola, pero el catálogo "
                        f"solo tiene '{calc_result['material_name']}' como "
                        "opción. Se cotiza con esa variante — confirmar "
                        "con operador antes de generar PDF."
                    )
                    existing = calc_result.setdefault("warnings", [])
                    if _w not in existing:
                        existing.append(_w)
                    logging.warning(
                        f"[variant-negated-agent] '{_kw}' negado por brief "
                        f"pero match es '{calc_result['material_name']}' "
                        f"para {save_to_qid}"
                    )
                    break

            # ── Post-calculate deterministic validation ──
            if calc_result.get("ok"):
                validation = validate_despiece(calc_result)
                if not validation.ok:
                    calc_result["_validation_errors"] = validation.errors
                    calc_result["_validation_warnings"] = validation.warnings
                    calc_result["_validation_note"] = (
                        "⚠️ ERRORES DE VALIDACIÓN DETECTADOS. "
                        "Corregir los datos y volver a calcular con calculate_quote. "
                        "NO llamar a generate_documents hasta resolver estos errores."
                    )
                    logging.warning(f"Validation FAILED for {save_to_qid}: {validation.errors}")
                else:
                    if validation.warnings:
                        calc_result["_validation_warnings"] = validation.warnings
                    calc_result["_review_checklist"] = (
                        "ANTES de llamar a generate_documents, revisá:\n"
                        "1. ¿Las piezas coinciden con lo que pidió el operador?\n"
                        "2. ¿El material es correcto?\n"
                        "3. ¿Pileta/anafe/colocación coinciden con el pedido?\n"
                        "4. ¿Los m² tienen sentido para las medidas dadas?\n"
                        "5. ¿El flete es para la zona correcta?"
                    )

                # Build deterministic Paso 2 text — Claude must use this verbatim
                from app.modules.quote_engine.calculator import build_deterministic_paso2
                calc_result["_paso2_rendered"] = build_deterministic_paso2(calc_result)
                logging.info(f"Deterministic Paso 2 built for {save_to_qid} ({len(calc_result['_paso2_rendered'])} chars)")

            # Persist breakdown + change history to DB
            if calc_result.get("ok"):
                try:
                    # Build change log entry
                    old_q = await db.execute(select(Quote).where(Quote.id == save_to_qid))
                    old_quote = old_q.scalar_one_or_none()
                    change_entry = {
                        "timestamp": datetime.now().isoformat(),
                        "action": "calculate_quote",
                        "material": calc_result.get("material_name"),
                        "total_ars_before": old_quote.total_ars if old_quote else None,
                        "total_usd_before": old_quote.total_usd if old_quote else None,
                        "total_ars_after": calc_result.get("total_ars"),
                        "total_usd_after": calc_result.get("total_usd"),
                        "user_message": current_user_message[:200],
                    }
                    # Append to existing history
                    history = list(old_quote.change_history or []) if old_quote else []
                    history.append(change_entry)

                    # PR #19 — propagar is_edificio del calc_result a la
                    # columna is_building del Quote para que el dashboard
                    # muestre el badge OBRA en edificios single-material
                    # (DINALE, Estudio 72 individual, etc.). Antes solo se
                    # marcaba en el flow building_parent multi-material.
                    #
                    # Preservar keys de dual_read que el reemplazo completo
                    # de calc_result borraba (causaba que al confirmar Paso 2
                    # el dual_read corriera de nuevo y apareciera otra card).
                    _merged_bd = dict(calc_result)
                    if old_quote:
                        _prior_calcs = _stash_prior_calcs(
                            old_quote.quote_breakdown,
                            calc_result.get("material_name") or "",
                        )
                        if _prior_calcs:
                            _merged_bd["_prior_calcs"] = _prior_calcs
                    if old_quote and isinstance(old_quote.quote_breakdown, dict):
                        for _keep_key in (
                            "dual_read_result", "verified_measurements",
                            "verified_context", "dual_read_planilla_m2",
                            "dual_read_crop_label", "files_v2",
                            "project_source", "lectura_fallida",
                            "plano_sin_leer", "plano_reemplazado",
                            # El análisis del brief alimenta la pantalla Contexto: sin esto, al
                            # calcular se perdía y Contexto mostraba todo en «FALTA».
                            "context_analysis_pending", "verified_context_analysis",
                            "brief_analysis", "brief_original",
                            "opciones_material",
                            # Lo que el operador contestó por ambiente (pileta, zócalo, anafe): sin esto el
                            # cálculo lo perdía y el siguiente turno lo volvía a preguntar.
                            "servicios_por_ambiente",
                        ):
                            if _keep_key in old_quote.quote_breakdown and _keep_key not in _merged_bd:
                                _merged_bd[_keep_key] = old_quote.quote_breakdown[_keep_key]
                        # Lo que el Paso 2 guardó del pedido (ambiente, plazo, zócalo…): el cálculo no lo produce y no lo pisa.
                        from app.modules.quote_engine.calc_preserva import preservar_claves_pedido
                        preservar_claves_pedido(_merged_bd, old_quote.quote_breakdown)

                    # PR #434 — modo products_only: `material_name = ""`
                    # en el calc_result, pero el listado del dashboard
                    # debe mostrar el label descriptivo (PR #428). Sin
                    # este helper, este handler de calculate_quote
                    # sobrescribía con "" cada vez que Sonnet recotaba
                    # un products_only (turno 2+ del operador).
                    from app.modules.quote_engine.products_only_detector import (
                        resolve_material_label_for_db,
                    )
                    _values = {
                        "quote_breakdown": _merged_bd,
                        "total_ars": calc_result.get("total_ars"),
                        "total_usd": calc_result.get("total_usd"),
                        "material": resolve_material_label_for_db(calc_result),
                        "change_history": history,
                    }
                    if calc_result.get("is_edificio"):
                        _values["is_building"] = True
                    # La localidad del cálculo (flete) también va a su columna: sin esto el
                    # presupuesto quedaba con localidad vacía aunque el desglose dijera Funes.
                    _loc_calc = str(_merged_bd.get("localidad") or "").strip()
                    _era_defecto = _merged_bd.get("localidad_source") == "defecto"
                    _cambia = _era_defecto and old_quote is not None and _loc_calc.lower() != (old_quote.localidad or "").strip().lower()
                    if _cambia:
                        _merged_bd.pop("localidad_source", None)
                        from app.modules.agent.material_siblings import _rearmar_obra
                        _rearmar_obra(old_quote, _merged_bd, _values, _loc_calc)
                    if _loc_calc and old_quote is not None and (_cambia or not (old_quote.localidad or "").strip()):
                        _values["localidad"] = _loc_calc[:200]
                    await db.execute(
                        update(Quote).where(Quote.id == save_to_qid).values(**_values)
                    )
                    # Audit: quote.calculated. Punto canónico único.
                    await _audit(
                        db, event_type="quote.calculated", source="calculator",
                        summary=f"Quote calculated: {calc_result.get('material_name','?')} | "
                                f"ARS {change_entry['total_ars_before']}→{change_entry['total_ars_after']}",
                        request=request, quote_id=save_to_qid,
                        payload={
                            "material": calc_result.get("material_name"),
                            "total_ars_before": change_entry["total_ars_before"],
                            "total_ars_after": change_entry["total_ars_after"],
                            "total_usd_before": change_entry["total_usd_before"],
                            "total_usd_after": change_entry["total_usd_after"],
                            "is_edificio": bool(calc_result.get("is_edificio")),
                            "validation_ok": not bool(calc_result.get("_validation_errors")),
                        },
                    )
                    await db.commit()
                    # Vigía: marca «Revisar» de la lista para presupuestos que armó la IA sola.
                    try:
                        from app.modules.agent.router import _alertas_vigia_calculo
                        from app.modules.quote_engine.vigia import refrescar_marca
                        if old_quote is not None:
                            await refrescar_marca(db, save_to_qid, _alertas_vigia_calculo(old_quote, _merged_bd))
                    except Exception:  # noqa: BLE001
                        logging.warning("[vigia] no se pudo marcar el presupuesto", exc_info=True)
                    logging.info(f"Saved breakdown for {save_to_qid} after calculate_quote | ARS: {change_entry['total_ars_before']} → {change_entry['total_ars_after']}")
                    # Plano/brief con «opción 1/2/3» de material: un presupuesto por opción (una sola vez).
                    try:
                        from app.modules.quote_engine.material_options import (
                            create_option_quotes, detect_all_options,
                        )
                        from app.modules.quote_engine.calculator import calculate_quote as _calc_base

                        def _calc_opt(data):
                            res = _calc_base(data)
                            if res.get("ok"):
                                _mq.volver_a_sacar(res, calc_result.get(_mq.CLAVE) or {})
                                volver_a_eliminar(res, calc_result)  # tampoco cobra lo eliminado en Cálculo
                            return res
                        _obd = old_quote.quote_breakdown if old_quote and isinstance(old_quote.quote_breakdown, dict) else {}
                        _es_obra_edificio = bool(
                            str(getattr(old_quote, "quote_kind", "") or "").startswith("building")
                            or getattr(old_quote, "is_building", False) or calc_result.get("is_edificio")
                        )
                        _es_opcion_hija = bool(
                            old_quote is not None and (
                                old_quote.parent_quote_id
                                or (old_quote.comparison_group_id and old_quote.comparison_group_id != old_quote.id)
                            )
                        )
                        if old_quote is not None and _merged_bd.get("opciones_material") \
                                and not _es_obra_edificio and not _es_opcion_hija:
                            # La base se recalculó: las opciones en borrador siguen su despiece.
                            from app.modules.quote_engine.material_options import resync_option_quotes
                            if await resync_option_quotes(db, old_quote, inputs, _merged_bd, calculate=_calc_opt):
                                await db.commit()
                        elif old_quote is not None and not _es_obra_edificio and not _es_opcion_hija:
                            _opts = detect_all_options(
                                "\n".join([str(_obd.get("brief_original") or ""), current_user_message or ""]),
                                "\n".join(str(n) for n in ((_obd.get("dual_read_result") or {}).get("notas_del_plano") or [])),
                                _obd,
                            )
                            if _opts:
                                _made, _skip = await create_option_quotes(
                                    db, old_quote, inputs, _merged_bd, _opts, calculate=_calc_opt,
                                )
                                _info_opc = {"pedidas": _opts, "creadas": _made, "no_procesadas": _skip}
                                if _skip:
                                    calc_result.setdefault("_validation_warnings", []).append(
                                        "Opciones de material NO procesadas (no están en el catálogo): " + ", ".join(_skip)
                                    )
                                if _made:
                                    _merged_bd["opciones_material"] = _info_opc
                                    await db.execute(
                                        update(Quote).where(Quote.id == save_to_qid).values(
                                            quote_breakdown=_merged_bd, quote_kind="obra_material",
                                            comparison_group_id=old_quote.comparison_group_id or save_to_qid,
                                        )
                                    )
                                    await db.commit()
                                    calc_result["_opciones_material"] = _info_opc
                                else:
                                    # Sin nada creado: se deja la marca para no reintentar en cada cálculo.
                                    _merged_bd["opciones_material"] = _info_opc
                                    await db.execute(
                                        update(Quote).where(Quote.id == save_to_qid).values(quote_breakdown=_merged_bd)
                                    )
                                    await db.commit()
                    except Exception as _e_opt:  # noqa: BLE001
                        logging.warning(f"[material-options] no se pudieron crear: {_e_opt}")
                        try:
                            await db.rollback()
                        except Exception:  # noqa: BLE001
                            pass
                    # PR #385 — diff del breakdown post-calculate_quote. Clave
                    # para detectar qué piezas/totales se persistieron vs qué
                    # había antes. Si acá el input del tool dice isla=1.80 pero
                    # el breakdown tiene isla=2.03 → bug en el calculador.
                    try:
                        from app.modules.agent._trace import log_bd_mutation
                        log_bd_mutation(
                            save_to_qid,
                            "calculate-quote-save",
                            old_quote.quote_breakdown if old_quote else {},
                            _merged_bd,
                        )
                    except Exception:
                        pass
                except Exception as e:
                    logging.warning(f"Could not save breakdown for {save_to_qid}: {e}")
            calc_result["quote_id"] = save_to_qid
            from app.modules.quote_engine.recalc_options import CLAVES_DEL_PEDIDO
            return {k: v for k, v in calc_result.items() if k not in (*CLAVES_DEL_PEDIDO, "mo_quitados", "calc_edits", "lineas_eliminadas")}
        elif name == "patch_quote_mo":
            # ── Modify MO items directly without recalculating everything ──
            target_qid = quote_id
            remove_keywords = [kw.lower() for kw in inputs.get("remove_items", [])]
            add_colocacion = inputs.get("add_colocacion", False)
            from app.modules.quote_engine.mo_quitados import CLAVE, apagar_opciones, coincide, firma, renglon
            add_flete_localidad = inputs.get("add_flete")
            # PR #443 — `flete_qty` parameter (caso DYSCON 29/04/2026):
            # operador escribió "modificá flete a 4 fletes". Sonnet
            # llamó patch_quote_mo con remove_items=['flete'] (eliminó
            # el viejo) sin add_flete o con add_flete pero qty=1
            # hardcodeado. Resultado: flete desaparece de mo_items y
            # el total queda mal por -$300K. Ahora `flete_qty` se
            # pasa explícito (default 1) y `add_flete` REEMPLAZA el
            # flete existente en lugar de skipear.
            try:
                add_flete_qty = int(inputs.get("flete_qty") or 1)
            except (TypeError, ValueError):
                add_flete_qty = 1

            try:
                q_result = await db.execute(select(Quote).where(Quote.id == target_qid))
                target_quote = q_result.scalar_one_or_none()
                if not target_quote or not target_quote.quote_breakdown:
                    return {"ok": False, "error": f"Quote {target_qid} no tiene breakdown"}

                bd = dict(target_quote.quote_breakdown)
                if bd.get("_quote_mode") == "products_only":
                    return {
                        "ok": False,
                        "error": "Presupuesto de solo producto: no tiene mano de obra para modificar.",
                    }
                if add_colocacion and bd.get("is_edificio"):
                    return {
                        "ok": False,
                        "error": (
                            "En edificio no se cobra colocación (regla del sistema). "
                            "Si el operador la pidió igual, recotizar con calculate_quote."
                        ),
                    }
                # Con líneas eliminadas en Cálculo: se cambia sobre el cálculo entero y al final se vuelven a sacar.
                from app.modules.quote_engine.calc_edit import CLAVE_ELIMINADAS, volver_a_eliminar, without_edits
                _previo = bd
                if bd.get(CLAVE_ELIMINADAS):
                    bd = dict(without_edits(bd))
                original_mo = list(bd.get("mo_items", []))
                new_mo = []
                removed = []

                # Remove items matching keywords.
                # PR #443 — si `add_flete` se pasó, NO eliminar el flete
                # acá (lo reemplazamos abajo). Sin esto, `remove_items=
                # ['flete']` + `add_flete` borraba el flete y luego el
                # `add_flete` se ejecutaba aparte — duplicación de
                # responsabilidad y confusión.
                _will_replace_flete = bool(add_flete_localidad)
                for item in original_mo:
                    desc_lower = (item.get("description") or "").lower()
                    should_remove = any(coincide(kw, desc_lower) for kw in remove_keywords)
                    if should_remove and _will_replace_flete and "flete" in desc_lower:
                        # No eliminar acá — `add_flete` abajo lo reemplaza.
                        new_mo.append(item)
                        continue
                    if should_remove:
                        removed.append(item["description"])
                    else:
                        new_mo.append(item)

                # Add colocación if requested
                if add_colocacion:
                    # Check if already exists
                    has_col = any("colocación" in (m.get("description") or "").lower() or "colocacion" in (m.get("description") or "").lower() for m in new_mo)
                    if not has_col:
                        mat_type = bd.get("material_type", "nacional")
                        is_sint = mat_type in ("sintetico", "sintético")
                        sku = _sku_mano_de_obra("colocacion", is_sint)
                        col_result = catalog_lookup("labor", sku)
                        if col_result.get("found"):
                            price = col_result.get("price_ars", 0)
                            base = col_result.get("price_ars_base", price)
                            qty = max(bd.get("material_m2", 1), 1.0)
                            new_mo.append({"description": "Colocación", "quantity": round(qty, 2), "unit_price": price, "base_price": base, "total": round(price * qty)})

                # Add/replace flete if requested.
                # PR #443 — IDEMPOTENTE: si ya hay flete, lo REEMPLAZA
                # (no skipea). Permite "modificar" cantidad sin tener
                # que pasar `remove_items` previo. Y respeta `flete_qty`
                # del operador (default 1).
                if add_flete_localidad:
                    # Drop cualquier flete existente — vamos a agregar
                    # uno nuevo limpio con la qty correcta.
                    new_mo = [
                        m for m in new_mo
                        if "flete" not in (m.get("description") or "").lower()
                    ]
                    from app.modules.quote_engine.calculator import _find_flete
                    flete_result = _find_flete(add_flete_localidad)
                    if flete_result.get("found"):
                        price = flete_result.get("price_ars", 0)
                        base = flete_result.get("price_ars_base", price)
                        # `quantity` viene del operador (flete_qty),
                        # no hardcodeado a 1. Total = price × qty.
                        _flete_item = {
                            "description": f"Flete + toma medidas {add_flete_localidad}",
                            "quantity": add_flete_qty,
                            "unit_price": price,
                            "base_price": base,
                            "total": round(price * add_flete_qty),
                        }
                        # Mismo flag que arma calculate_quote: sin él el
                        # validador de IVA bloquea el PDF en Piñero/Cañada/Alvear.
                        if flete_result.get("price_includes_vat"):
                            _flete_item["price_includes_vat"] = True
                        new_mo.append(_flete_item)
                    else:
                        # Localidad inválida — error ruidoso. Sin esto,
                        # Sonnet podría declarar "flete agregado" pero
                        # el handler ignora silenciosamente (mismo
                        # patrón Issue #422).
                        return {
                            "ok": False,
                            "error": (
                                f"⛔ Localidad '{add_flete_localidad}' no "
                                f"encontrada en delivery-zones. "
                                f"Verificar nombre o agregar al catálogo."
                            ),
                        }

                # Recalculate totals — misma fórmula que calculate_quote
                # (descuento de MO sin flete, sobrante, piletas, moneda).
                from app.modules.quote_engine.calculator import compute_mo_totals
                bd["mo_items"] = new_mo
                # Las opciones siguen a los renglones, y lo sacado queda anotado para que un recálculo no lo devuelva.
                apagar_opciones(bd, removed)
                if add_colocacion:
                    bd["colocacion"] = any("colocaci" in (m.get("description") or "").lower() for m in new_mo)
                if add_flete_localidad:
                    bd["skip_flete"] = not any((m.get("description") or "").lower().startswith("flete") for m in new_mo)
                _cobrados = {renglon(m) for m in new_mo}
                _anotados = dict(bd.get(CLAVE) or {})
                _anotados.update({renglon({"description": d}): "" for d in removed})
                bd[CLAVE] = {
                    c: firma(target_quote, bd, c) if c in {renglon({"description": d}) for d in removed} else f
                    for c, f in _anotados.items() if c not in _cobrados
                }
                if add_flete_localidad:
                    bd["flete_qty"] = add_flete_qty
                    bd["localidad"] = add_flete_localidad
                currency = bd.get("material_currency", "ARS")
                # material_total may not exist in breakdowns saved by generate_documents
                material_total = bd.get("material_total")
                if material_total is None:
                    # Reconstruct from m2 * price_unit
                    m2 = bd.get("material_m2", 0)
                    price_unit = bd.get("material_price_unit", 0)
                    material_total = round(m2 * price_unit)
                    bd["material_total"] = material_total
                    logging.info(f"Reconstructed material_total={material_total} from {m2} * {price_unit}")

                _t = compute_mo_totals(
                    new_mo,
                    bd.get("sinks") or [],
                    bd.get("mo_discount_pct") or 0,
                    currency,
                    material_total,
                    bd.get("sobrante_total") or 0,
                )
                bd["mo_discount_amount"] = _t["mo_discount_amount"]
                bd["total_mo_ars"] = _t["total_mo_ars"]
                bd["total_ars"] = _t["total_ars"]
                bd["total_usd"] = _t["total_usd"]
                # Lo eliminado en Cálculo sigue eliminado (y con «eliminada» para deshacer), salvo lo recién agregado.
                volver_a_eliminar(bd, _previo, [p for p, pidio in (("coloca", add_colocacion), ("flete", add_flete_localidad)) if pidio])

                # Save to DB
                history = list(target_quote.change_history or [])
                history.append({
                    "timestamp": datetime.now().isoformat(),
                    "action": "patch_quote_mo",
                    "removed": removed,
                    "total_ars_before": target_quote.total_ars,
                    "total_ars_after": bd["total_ars"],
                    "total_usd_before": target_quote.total_usd,
                    "total_usd_after": bd["total_usd"],
                    "user_message": current_user_message[:200],
                })

                await db.execute(
                    update(Quote).where(Quote.id == target_qid).values(
                        quote_breakdown=bd,
                        total_ars=bd["total_ars"],
                        total_usd=bd["total_usd"],
                        change_history=history,
                    )
                )
                # Audit: quote.patched_mo. Punto canónico único.
                await _audit(
                    db, event_type="quote.patched_mo", source="agent",
                    summary=f"MO patched (removed={removed}, "
                            f"add_colocacion={add_colocacion}, add_flete={add_flete_localidad})",
                    request=request, quote_id=target_qid,
                    payload={
                        "removed": removed,
                        "add_colocacion": bool(add_colocacion),
                        "add_flete_localidad": add_flete_localidad,
                        "add_flete_qty": add_flete_qty,
                        "total_ars_before": target_quote.total_ars,
                        "total_ars_after": bd["total_ars"],
                    },
                )
                await db.commit()

                added = []
                if add_colocacion: added.append("Colocación")
                if add_flete_localidad: added.append(f"Flete {add_flete_localidad}")

                logging.info(f"patch_quote_mo {target_qid}: removed={removed}, added={added}, total_ars={bd['total_ars']}, total_usd={bd['total_usd']}")

                return {
                    "ok": True,
                    "quote_id": target_qid,
                    "removed": removed,
                    "added": added,
                    "mo_items": [{"description": m["description"], "total": m["total"]} for m in new_mo],
                    "total_ars": bd["total_ars"],
                    "total_usd": bd["total_usd"],
                    "material": bd.get("material_name"),
                }
            except Exception as e:
                logging.error(f"patch_quote_mo error for {target_qid}: {e}", exc_info=True)
                return {"ok": False, "error": str(e)[:200]}
        else:
            return {"error": f"Tool desconocida: {name}"}
