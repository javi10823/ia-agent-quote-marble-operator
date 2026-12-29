"""Un presupuesto por material cuando el brief de texto pide varios.

El presupuesto que el operador está viendo se queda con la PRIMERA sección. Las demás se crean acá,
cada una con su propio brief (chips + lo común de la obra + su sector), su despiece y su contexto,
enlazadas a la misma obra (`parent_quote_id`). Así todo lo que sigue (guards, cálculo, PDF) trabaja
sobre un brief de un solo material.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import unicodedata
import uuid
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine.brief_splitter import Split

logger = logging.getLogger(__name__)


def ambiente_bd(section) -> dict | None:
    """`bd["ambiente"]` del presupuesto que arma esta sección, o None si el splitter no supo el ambiente.

    {clave, etiqueta, orden, orden_material}: la clave es única dentro del pedido («bano», «bano-2»); `orden` es el
    lugar del ambiente en el pedido y `orden_material` el del material dentro del ambiente. Con ellos el backend
    calcula las letras (A, B, C) siempre en el mismo orden."""
    clave = getattr(section, "ambiente_clave", "") or ""
    if not clave:
        return None
    out = {"clave": clave, "etiqueta": section.ambiente_etiqueta or clave.title(),
           "orden": int(section.ambiente_orden or 0), "orden_material": int(section.orden_material or 0)}
    if getattr(section, "elegir_material", False):
        out["elegir_material"] = True
    return out


def ambiente_de_plano(dual_result: dict | None) -> dict | None:
    """`bd["ambiente"]` de un pedido que entra con PLANO: un solo ambiente, el del primer sector que lee el plano.

    Sin esto `GET /pedido` lo mandaba a la vista «vieja» (solo los pedidos de texto escribían `ambiente`). Los demás
    sectores del plano quedan como sub-ambientes del mismo presupuesto (isla, lavadero…), igual que en los de texto."""
    from app.modules.quote_engine.context_requirements import ambientes_del_quote

    primero = next(iter(ambientes_del_quote({"dual_read_result": dual_result or {}})), None)
    if not primero or not primero.get("clave"):
        return None
    return {"clave": primero["clave"], "etiqueta": primero.get("etiqueta") or primero["clave"].title(), "orden": 1, "orden_material": 0}


def card_sin_medidas(section) -> dict | None:
    """Tarjeta de un ambiente que el brief nombra SIN medidas («vanitory, después te paso la medida»).

    Sin esto el presupuesto no se creaba y el ambiente se perdía sin aviso. Queda un sector del ambiente sin tramos
    y con `piezas_sin_medida`: el Paso 2 pregunta su pileta y zócalo y pide la medida antes de confirmar."""
    clave = getattr(section, "ambiente_clave", "") or ""
    if not clave:
        return None
    from app.modules.quote_engine.context_requirements import ambientes_config

    base = re.sub(r"-\d+$", "", clave)
    pieza = getattr(section, "ambiente_pieza", "") or (ambientes_config().get(base) or {}).get("etiqueta") or clave.title()
    return {
        "source": "TEXT",
        "view_type": "texto",
        "sectores": [{
            "id": "sector_1", "tipo": base, "etiqueta": section.ambiente_etiqueta or pieza,
            "tramos": [], "piezas_sin_medida": [pieza], "ambiguedades": [], "_manual": True,
        }],
        "sin_medida": [pieza],
        "m2_warning": f"No se leyó la medida de: {pieza}. Cargala en el Paso 2.",
        "requires_human_review": False, "otros_materiales": [], "material_principal": None, "conflict_fields": [],
        "_retry": True,
    }


def poner_plazo_del_operador(bd: dict, plazo) -> None:
    """El plazo que escribió el operador queda en `plazo` (lo que lee el Paso 2) y en `delivery_days`."""
    v = str(plazo or "").strip()
    if v:
        bd["plazo"] = v
        bd["delivery_days"] = v


def localidad_de_contexto(context) -> str | None:
    """Localidad que el análisis del brief encontró (para la obra por defecto)."""
    if not isinstance(context, dict):
        return None
    for e in context.get("data_known") or []:
        if isinstance(e, dict) and str(e.get("field", "")).lower() == "localidad" and str(e.get("value") or "").strip():
            return str(e["value"]).strip()
    raw = context.get("_brief_analysis_raw")
    v = raw.get("localidad") if isinstance(raw, dict) else None
    return str(v).strip() if isinstance(v, str) and v.strip() else None


def localidad_del_pedido(actual, bd, context, hermanos=()) -> str | None:
    """La localidad del pedido. La que ya tiene el presupuesto (la escribió el operador) manda siempre; si no, la que
    encontró el análisis del brief (el de este presupuesto o, si no, el de un hermano). Sin ninguna: None (no se inventa)."""
    if es_localidad_por_defecto(bd):
        actual, bd = None, None
    for v in (actual, (bd or {}).get("localidad"), localidad_de_contexto(context),
              *[h.get("localidad") for h in hermanos or [] if isinstance(h, dict)]):
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


# La localidad que puso el sistema (la de Configuración) se marca y vale como «vacía»: cualquier dato real la reemplaza.
_CLAVES_DE_PERSONA = r"(?i)\b(cliente|contacto|arq\.?|arquitect[oa]|estudio)\s*:\s*[^,;.\n|·•]*?(?=\s[-–—/]\s|[,;.\n|·•]|$)"
_CALLES = r"(?i)\b(calle|av\.?|avda\.?|avenida|bv\.?|boulevard|pasaje)\s+[^,;.\n|\d]*"
_FRASES_DE_LUGAR = (
    r"\b(?:localidad|ciudad|zona) (?:de )?(\w+)",
    r"\b(?:obra|colocacion|colocar|instalacion|entrega|flete|envio) (?:es )?(?:en|a|para) (\w+)",
    r"\b(?:vivo|vive|viven|estoy|somos|soy) (?:en|de) (\w+)",
)
_NO_SON_LUGARES = frozenset(
    "el la los las un una su mi tu de del al obra fabrica taller local casa depto departamento edificio cocina bano "
    "lavadero quincho isla parrilla planta piso fecha cuotas efectivo pesos dolares semanas dias mismo nuestro "
    "coordinar domicilio definir confirmar cargo convenir".split())


def _rearmar_obra(q, bd: dict, cols: dict, localidad: str) -> None:
    """La obra sugerida («{cliente} - {localidad}») sigue a la localidad; la que escribió el operador no se toca."""
    from app.modules.quote_engine.context_requirements import obra_por_defecto

    if bd.get("project_source") == "inferred":
        obra = obra_por_defecto(q.client_name, localidad)
        if obra and (getattr(q, "project", None) or "").endswith(f"- {getattr(q, 'localidad', '')}"):
            cols["project"] = obra


def _se_puede_reemplazar(q, bd: dict) -> bool:
    """La de defecto se pisa solo en un presupuesto sin generar ni enviar; uno ya emitido no se toca."""
    from app.modules.quote_engine.pedido import congelado

    return es_localidad_por_defecto(bd) and not congelado(q)


def _marcar_flete_viejo(bd: dict) -> None:
    if bd.get("mo_items"):  # el flete calculado es el de la localidad anterior: no se emite sin recalcular
        bd["calculo_desactualizado"] = True


def es_localidad_por_defecto(bd) -> bool:
    return (bd or {}).get("localidad_source") == "defecto"


def localidad_para_completar(texto: str | None, cliente: str | None = None) -> str | None:
    """La localidad por defecto de Configuración, para un pedido que no dice ninguna.

    Devuelve None (se pregunta, como antes) si el texto nombra OTRA zona de flete o un lugar que no conocemos
    («obra en Casilda»). El nombre del cliente y las calles no cuentan como lugar."""
    from app.core.company_config import get as cfg, localidad_por_defecto

    def _plano(s: str) -> str:
        n = unicodedata.normalize("NFD", (s or "").lower())
        return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(c for c in n if unicodedata.category(c) != "Mn")).split()) + " "

    defecto = localidad_por_defecto()
    limpio = re.sub(_CALLES, " ", re.sub(_CLAVES_DE_PERSONA, " ", texto or ""))
    plano = _plano(limpio)
    if (cliente or "").strip():
        plano = plano.replace(_plano(cliente), " ")
    zonas = {a: z for a, z in (cfg("zone_aliases", {}) or {}).items() if isinstance(z, dict)}  # sin `_comment`
    propio = zonas.get(defecto, {}).get("sku")
    for alias, zona in zonas.items():
        if zona.get("sku") != propio and _plano(alias) in plano:
            return None
    conocidas = [_plano(a) for a in [defecto, *zonas]]
    for frase in _FRASES_DE_LUGAR:
        for m in re.finditer(frase, plano):
            resto = " " + plano[m.start(1):]
            if m.group(1).isdigit() or m.group(1) in _NO_SON_LUGARES or any(resto.startswith(z) for z in conocidas):
                continue
            return None
    return defecto.title()


async def guardar_localidad_en_hermanos(db, raiz_id: str, loc: str, por_defecto: bool = False) -> None:
    """La localidad del pedido llega a los presupuestos hermanos que no la tienen (columna y `bd.localidad`). No pisa
    la que ya tienen, y si su obra era la sugerida («{cliente} - {localidad}») la recalcula con la ciudad. No hace commit."""
    from sqlalchemy import select, update

    from app.modules.quote_engine.context_requirements import obra_por_defecto

    hijos = (await db.execute(select(Quote).where(Quote.parent_quote_id == raiz_id))).scalars().all()
    for h in hijos:
        hbd = dict(h.quote_breakdown or {})
        cols: dict = {}
        reemplazable = _se_puede_reemplazar(h, hbd) and not por_defecto
        if reemplazable and loc.strip().lower() != str(hbd.get("localidad") or "").strip().lower():
            _marcar_flete_viejo(hbd)
        propia = "" if reemplazable else (h.localidad or "").strip()
        if not propia:
            cols["localidad"] = loc
        if reemplazable or not str(hbd.get("localidad") or "").strip():
            hbd["localidad"] = propia or loc
            if por_defecto and not propia:
                hbd["localidad_source"] = "defecto"
            else:
                hbd.pop("localidad_source", None)
            cols["quote_breakdown"] = hbd
        if hbd.get("project_source") == "inferred" and (reemplazable or not (h.project or "").strip()):
            obra = obra_por_defecto(h.client_name, propia or loc)
            if obra:
                cols["project"] = obra
        if cols:
            await db.execute(update(Quote).where(Quote.id == h.id).values(**cols))


def poner_obra_en_contexto(context, obra: str) -> None:
    """La card de contexto muestra la obra que se guardó (la del pedido), no la que adivinó el análisis."""
    if not isinstance(context, dict) or not obra:
        return
    known = context.setdefault("data_known", [])
    for e in known:
        if isinstance(e, dict) and str(e.get("field", "")).lower() in ("proyecto", "obra"):
            e["value"], e["source"] = obra, "quote"
            return
    known.append({"field": "Proyecto", "value": obra, "source": "quote"})


def obra_del_pedido(texto: str, info: dict, base: dict, context) -> tuple[str, str | None]:
    """(obra, project_source) de un presupuesto armado por ambiente.

    La «Obra:» explícita del brief manda. Si no, la obra por defecto de la config (`{cliente} - {localidad}`), marcada
    `inferred`. Nunca el nombre de la sección, el chip «Ambiente» del Paso 1 ni «cliente - material». Sin cliente o
    localidad: vacía, también `inferred` (el Paso 2 la pide y, al cargar la localidad, se arma sola)."""
    from app.modules.quote_engine.context_requirements import obra_por_defecto

    if re.search(r"(?i)\b(obra|proyecto)\s*:", texto or "") and (info.get("project") or "").strip():
        return info["project"].strip(), None
    cliente = info.get("client_name") or base.get("client_name")
    loc = base.get("localidad") or localidad_de_contexto(context)
    return (obra_por_defecto(cliente, loc) or "", "inferred")


def aplicar_obra_del_pedido(persist_update: dict, persist_bd: dict, texto: str, info: dict, base: dict, context) -> None:
    """La obra de la RAÍZ de un pedido por ambiente: la misma lógica que la de sus hermanos (`obra_del_pedido`).

    Escribe `project` en `persist_update` y `project_source` en `persist_bd`. La raíz no pasa por la sugerencia de
    «cliente - material» de los presupuestos de antes: el material no es una obra."""
    obra, src = obra_del_pedido(texto, info, base, context)
    persist_update["project"] = obra
    poner_obra_en_contexto(context, obra)
    if src == "inferred":
        persist_bd["project_source"] = "inferred"
    else:
        persist_bd.pop("project_source", None)


async def _build_one(
    split: Split, i: int, base: dict, *, parse_card: Callable[..., Awaitable], build_context: Callable[..., Awaitable],
    extract_info: Callable[[str], dict], cfg: dict,
) -> dict | None:
    section = split.secciones[i]
    text = split.section_text(i)
    info = extract_info(text)
    ambiente = ambiente_bd(section)
    obra_explicita = bool(re.search(r"(?i)\b(obra|proyecto)\s*:", text or ""))
    if ambiente:
        # Por ambiente la obra es la del pedido: nunca el nombre de la sección ni el chip «Ambiente» del Paso 1.
        project = (info.get("project") or "") if obra_explicita else ""
    else:
        project = (
            (info.get("project") if obra_explicita else None) or section.nombre or info.get("project") or base.get("project") or ""
        )
    # El material de la sección (ya resuelto con su familia: «Granito Negro Brasil») manda sobre lo que la extracción
    # por texto saque del renglón («Negro Brasil» a secas, sin familia, no se encuentra en el catálogo).
    from app.modules.quote_engine.brief_splitter import _FAMILIAS

    _mi = info.get("material")
    if ambiente:
        # Por ambiente el material de la sección ya viene resuelto contra el catálogo: manda sobre lo extraído del texto.
        material = section.material or _mi
    else:
        material = _mi if _mi and any(f in _mi.lower() for f in _FAMILIAS) else (section.material or _mi)
    card = await parse_card(text, material or "", project)
    if not card and ambiente:
        card = card_sin_medidas(section)
        logger.info("[material-siblings] ambiente %s sin medidas: se crea con piezas_sin_medida", ambiente["clave"])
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
    # Un presupuesto que NO es una opción (p. ej. los baños en travertino al lado de dos opciones de cocina) no lleva
    # flete propio: lo carga el principal.
    card["flete_en_principal"] = split.textos is None or not section.alternativa
    context = await build_context(text, ctx_quote, card, cfg)
    project_source = None
    if ambiente:
        project, project_source = obra_del_pedido(text, info, base, context)
        poner_obra_en_contexto(context, project)
    plazo = (info.get("plazo") or base.get("plazo") or "").strip() or None
    return {"text": text, "card": card, "context": context, "client": ctx_quote["client_name"], "plazo": plazo,
            "project": project, "material": material, "nombre": section.nombre,
            "ambiente": ambiente, "project_source": project_source}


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
        bd_nuevo = {
            "dual_read_result": res["card"],
            "context_analysis_pending": res["context"],
            "brief_original": original_text,
            **({"ambiente": res["ambiente"]} if res.get("ambiente") else {}),
            **({"project_source": res["project_source"]} if res.get("project_source") else {}),
        }
        poner_plazo_del_operador(bd_nuevo, res.get("plazo"))
        cols: dict = {}
        if bd_nuevo.get("ambiente"):
            try:  # lo que su texto ya dice (pileta, zócalo, anafe) no se vuelve a preguntar
                from app.modules.quote_engine.precarga_plano import precargar
                precargar(bd_nuevo, cols, [res["text"]])
            except Exception:  # noqa: BLE001 — sin precarga se pregunta, como antes
                logger.exception("[precarga-pedido] sección %s", nombre)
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
            quote_breakdown=bd_nuevo,
            **cols,
        ))
        created.append({"id": qid, "material": res["material"], "nombre": res["nombre"],
                        "localidad": localidad_de_contexto(res["context"])})
    return created, failed


def _contexto_con_material(ctx, material: str):
    """Copia del análisis de contexto con el material cambiado (sin candidatos ni nota del material anterior)."""
    import copy

    out = copy.deepcopy(ctx)

    def _walk(o):
        if isinstance(o, dict):
            if str(o.get("field", "")).lower() == "material":
                o["value"] = material
                o.pop("candidatos", None)
                o.pop("note", None)
            for v in o.values():
                _walk(v)
        elif isinstance(o, list):
            for v in o:
                _walk(v)

    _walk(out)
    return out


async def clonar_para_materiales(db, quote, materiales: list[str], ambiente: dict | None = None) -> list[dict]:
    """Un presupuesto nuevo por cada material extra elegido en el Paso 2, con las MISMAS piezas.

    Se crean recién cuando el operador confirma la lista. Cada uno queda enlazado a la obra
    (`parent_quote_id`), con su propio flete (son alternativas: el cliente elige una) y su propio
    contexto por confirmar. Los materiales que el pedido ya tiene no se repiten. No hace commit.
    """
    import copy

    from sqlalchemy import or_, select

    from app.modules.quote_engine.text_parser import _same_material

    raiz = quote.parent_quote_id or quote.id
    grupo = (await db.execute(
        select(Quote).where(or_(Quote.id == raiz, Quote.parent_quote_id == raiz))
    )).scalars().all()
    if ambiente is not None:
        # Por ambiente: «ya tiene ese material» se mira solo dentro del ambiente (el mismo material puede estar en la
        # cocina y en el baño). Cada clon es un material más de ESE ambiente: sigue a los que ya hay.
        grupo = [g for g in grupo if ((g.quote_breakdown or {}).get("ambiente") or {}).get("clave") == ambiente["clave"]]
    ya = [g.material for g in grupo if g.material]
    bd0 = quote.quote_breakdown or {}
    creados: list[dict] = []
    siguiente = max([int(((g.quote_breakdown or {}).get("ambiente") or {}).get("orden_material") or 0) for g in grupo] + [-1]) + 1
    for mat in materiales:
        if any(_same_material(mat, y) for y in ya):
            continue
        bd = {k: copy.deepcopy(bd0[k]) for k in ("dual_read_result", "brief_original", "brief_analysis", "servicios_por_ambiente")
              if k in bd0}
        if ambiente is not None:
            bd["ambiente"] = {**{k: v for k, v in ambiente.items() if k != "elegir_material"}, "orden_material": siguiente}
            siguiente += 1
            for k in ("project_source", "localidad", "localidad_source", "plazo", "delivery_days"):
                if k in bd0:
                    bd[k] = bd0[k]
        if es_localidad_por_defecto(bd0):
            bd["localidad"], bd["localidad_source"] = bd0.get("localidad"), "defecto"
        if isinstance(bd.get("dual_read_result"), dict):
            bd["dual_read_result"]["flete_en_principal"] = False
        ctx = bd0.get("context_analysis_pending") or bd0.get("verified_context_analysis")
        if ctx:
            bd["context_analysis_pending"] = _contexto_con_material(ctx, mat)
        bd["material_name"] = mat
        msgs = [{"role": "user", "content": [{"type": "text", "text": bd.get("brief_original") or ""}]}]
        if bd.get("context_analysis_pending"):
            msgs.append({"role": "assistant",
                         "content": f"__CONTEXT_ANALYSIS__{json.dumps(bd['context_analysis_pending'], ensure_ascii=False)}"})
        qid = str(uuid.uuid4())
        db.add(Quote(
            id=qid, client_name=quote.client_name or "", project=quote.project or "", material=mat,
            localidad=quote.localidad, messages=msgs, status=QuoteStatus.DRAFT,
            source=quote.source or "operator", parent_quote_id=raiz, quote_kind="obra_material",
            quote_breakdown=bd,
        ))
        ya.append(mat)
        creados.append({"id": qid, "material": mat})
    return creados


# Datos del pedido que valen para TODOS los materiales (el material y las piezas no).
_COMPARTIDOS_COL = ("localidad", "anafe", "pileta", "colocacion", "client_name", "project")
_COMPARTIDOS_BD = ("localidad", "anafe", "pileta", "pileta_qty_cero", "zocalo", "plazo", "forma_pago", "tipo_obra", "colocacion")


async def propagar_a_hermanos(db, quote, cols: dict, bd: dict) -> list[str]:
    """Lo que el operador contestó en un presupuesto (localidad, anafe, pileta, zócalo…) se copia a los
    otros materiales del mismo pedido, solo donde todavía está vacío. Sin esto, el segundo material quedaba
    sin localidad (sin flete) y sin anafe aunque ya se hubieran contestado. Devuelve los ids tocados."""
    from sqlalchemy import or_, select, update

    from app.models.quote import Quote
    from app.modules.quote_engine.context_requirements import aplicar_zocalo_trasero, zocalo_lleva

    raiz = quote.parent_quote_id or quote.id
    hermanos = (await db.execute(
        select(Quote).where(or_(Quote.id == raiz, Quote.parent_quote_id == raiz), Quote.id != quote.id)
    )).scalars().all()
    tocados: list[str] = []
    spa_origen = bd.get("servicios_por_ambiente") or {}
    # Si lo contestó por ambiente, la pileta/zócalo se reparten por ambiente (más abajo), no se copian globales.
    saltear = {"pileta", "pileta_qty_cero", "zocalo"} if spa_origen else set()
    if spa_origen and any("anafe" in (r or {}) for r in spa_origen.values()):
        saltear.add("anafe")
    de_plano = bool((quote.quote_breakdown or {}).get("reparto_plano") or bd.get("reparto_plano"))
    if de_plano:  # cada presupuesto tiene ambientes distintos: nada de pileta/zócalo/anafe «globales»
        saltear = {"pileta", "pileta_qty_cero", "zocalo", "anafe"}
    mi_ambiente = (bd.get("ambiente") or (quote.quote_breakdown or {}).get("ambiente") or {}).get("clave")
    for h in hermanos:
        if getattr(h, "quote_kind", None) not in (None, "obra_material", "standard") and h.id != raiz:
            continue
        # Pedido por ambiente: lo contestado en un ambiente NO se copia a otro (dos baños no se pisan). Los presupuestos
        # de antes (sin ambiente) siguen propagando entre sí como siempre.
        if ((h.quote_breakdown or {}).get("ambiente") or {}).get("clave") != mi_ambiente:
            continue
        hbd = dict(h.quote_breakdown or {})
        hcols: dict = {}
        # La de defecto del hermano cuenta como vacía frente a una localidad real.
        nueva = cols.get("localidad") or bd.get("localidad")
        if nueva and _se_puede_reemplazar(h, hbd) and not es_localidad_por_defecto(bd):
            if nueva.strip().lower() != str(hbd.get("localidad") or "").strip().lower():
                _marcar_flete_viejo(hbd)
            hcols["localidad"] = hbd["localidad"] = nueva
            hbd.pop("localidad_source")
            _rearmar_obra(h, hbd, hcols, nueva)
        for k in _COMPARTIDOS_COL:
            if k in saltear:
                continue
            if k in cols and cols[k] is not None and getattr(h, k, None) in (None, "") and not (k in ("anafe", "colocacion") and getattr(h, k, None)):
                hcols[k] = cols[k]
        for k in _COMPARTIDOS_BD:
            if k in saltear:
                continue
            if k in bd and bd[k] not in (None, "") and hbd.get(k) in (None, ""):
                hbd[k] = bd[k]
        if "anafe" in bd and "anafe" not in (h.quote_breakdown or {}) and "anafe" not in saltear:
            hcols["anafe"] = bd["anafe"]
        if spa_origen:
            _repartir_por_ambiente(hbd, hcols, spa_origen)
        if not spa_origen and str(bd.get("zocalo") or "").startswith("Sí") and not any(
            t.get("zocalos") for s_ in ((hbd.get("dual_read_result") or {}).get("sectores")) or [] for t in s_.get("tramos") or []
        ):
            aplicar_zocalo_trasero(hbd, zocalo_lleva(bd["zocalo"])[1])
        if hcols or hbd != (h.quote_breakdown or {}):
            hcols["quote_breakdown"] = hbd
            await db.execute(update(Quote).where(Quote.id == h.id).values(**hcols))
            tocados.append(h.id)
    return tocados


def _repartir_por_ambiente(hbd: dict, hcols: dict, spa_origen: dict) -> None:
    """Pasa a un presupuesto hermano lo contestado por ambiente, solo para los ambientes que él tiene
    y donde todavía no hay respuesta. Con un solo ambiente queda como pileta/zócalo comunes; con varios,
    por ambiente. Modifica `hbd` y `hcols`."""
    from app.modules.quote_engine.context_requirements import (
        anafe_por_ambiente, aplicar_servicios_por_ambiente, aplicar_zocalo_trasero, modo_por_ambiente,
        pileta_a_codigo, zocalo_lleva,
    )

    amb = ambientes_del_quote_bd(hbd)
    if not amb:
        return
    hspa = {k: dict(v) for k, v in (hbd.get("servicios_por_ambiente") or {}).items()}
    for a in amb:
        origen = spa_origen.get(a["clave"])
        if origen:
            for k, v in origen.items():
                hspa.setdefault(a["clave"], {}).setdefault(k, v)
    if modo_por_ambiente(amb):
        aplicar_servicios_por_ambiente(hbd, hcols, hspa, amb, anafe_por_amb=anafe_por_ambiente(amb))
        return
    r = hspa.get(amb[0]["clave"]) or {}
    if r.get("pileta") is not None and hbd.get("pileta") in (None, ""):
        cod, txt = pileta_a_codigo(r["pileta"])
        hcols["pileta"] = cod
        hbd["pileta"] = txt
        hbd["pileta_qty_cero"] = cod is None
    if r.get("zocalo") is not None and hbd.get("zocalo") in (None, ""):
        lleva, alto = zocalo_lleva(r["zocalo"])
        hbd["zocalo"] = "Sí" + (f", {round(alto * 100)} cm" if alto else "") if lleva else "No lleva"
        if lleva:
            aplicar_zocalo_trasero(hbd, alto)
    if r.get("anafe") is not None and "anafe" not in hbd:
        hbd["anafe"] = bool(r["anafe"])
        hcols["anafe"] = bool(r["anafe"])


def ambientes_del_quote_bd(bd: dict) -> list[dict]:
    from app.modules.quote_engine.context_requirements import ambientes_del_quote

    return ambientes_del_quote(bd)


async def hermano_para_material(db, quote, material: str | None):
    """Elige a qué presupuesto del pedido le corresponde un cálculo con este material.

    - Si el propio presupuesto es de ese material → él mismo.
    - Si otro hermano es de ese material → ese hermano (así tres cálculos en un turno no se pisan).
    - Si el pedido tiene hermanos pero ninguno es de ese material → `None` (no se calcula en otro presupuesto).
    - Si el presupuesto no es parte de un pedido con hermanos → el mismo (comportamiento de siempre).
    Devuelve (quote_o_None, hay_hermanos)."""
    from sqlalchemy import or_, select

    from app.models.quote import Quote
    from app.modules.quote_engine.text_parser import _same_material

    raiz = quote.parent_quote_id or quote.id
    grupo = (await db.execute(
        select(Quote).where(or_(Quote.id == raiz, Quote.parent_quote_id == raiz))
    )).scalars().all()
    if len(grupo) < 2 or not (material or "").strip():
        return quote, False
    # primero el nombre exacto («Zeus» y «Zeus Suede» son dos presupuestos)
    exactos = [h for h in [quote, *grupo] if (h.material or "").strip().lower() == material.strip().lower()]
    if exactos:
        return exactos[0], True
    if _same_material(quote.material, material):
        return quote, True
    for h in grupo:
        if h.id != quote.id and _same_material(h.material, material):
            return h, True
    return None, True


# ═══ Plano con materiales por ambiente: un presupuesto por material ═══

_GRUPO_PLANO = {"clave": "plano", "etiqueta": "Plano", "orden": 1}
_NO_SE_COPIAN = ("files_v2", "dual_read_ai_original", "dual_read_ai_original_hash", "dual_read_ai_original_origen",
                 "ambiente", "reparto_plano", "datos_origen")


async def hijos_del_plano(db, quote_id: str) -> list:
    from sqlalchemy import select

    hijos = (await db.execute(select(Quote).where(Quote.parent_quote_id == quote_id))).scalars().all()
    return [h for h in hijos if (h.quote_breakdown or {}).get("reparto_plano")]


def _tocado(q) -> bool:
    """Ya confirmado, calculado, medido o emitido: releer el plano no lo puede pisar."""
    bd = q.quote_breakdown or {}
    estado = str(getattr(q.status, "value", q.status))
    return estado != "draft" or bool(q.pdf_url or q.excel_url) or any(
        bd.get(k) for k in ("verified_context_analysis", "verified_context", "verified_measurements",
                            "measurements_confirmed", "mo_items"))


REPARTO_EN_HIJO = ("Este presupuesto es una de las opciones de un plano repartido por material. Para volver a leer el "
                   "plano, subilo en el presupuesto principal del pedido.")


async def reparto_tocado(db, quote) -> str | None:
    """Por qué no se puede volver a leer un plano acá (None = se puede)."""
    from app.modules.agent.agent import REPARTO_YA_TRABAJADO
    from app.modules.quote_engine.reparto_plano import mismo_material

    propio = (quote.quote_breakdown or {}).get("reparto_plano")
    if propio and quote.parent_quote_id:
        return REPARTO_EN_HIJO
    hijos = await hijos_del_plano(db, quote.id)
    if not hijos and not propio:
        return None
    familia = [quote, *hijos]
    if any(_tocado(q) for q in familia):
        return REPARTO_YA_TRABAJADO
    # un material cambiado o un presupuesto quitado a mano es una decisión del operador: releer la pisaría
    repartos = [(q, (q.quote_breakdown or {}).get("reparto_plano") or {}) for q in familia]
    esperados = (propio or repartos[-1][1]).get("materiales") or []
    cambiado = any(r.get("material") and not mismo_material(q.material, r["material"]) for q, r in repartos)
    if cambiado or (esperados and len(esperados) != len(familia)):
        return REPARTO_YA_TRABAJADO
    return None


async def respuestas_del_reparto(db, quote) -> dict:
    """Lo que el operador contestó (no lo leído del plano) en los presupuestos de una lectura anterior."""
    out: dict = {}
    hijos = await hijos_del_plano(db, quote.id)
    for q in [quote, *hijos] if hijos else []:
        bd = q.quote_breakdown or {}
        origen = bd.get("servicios_origen") or {}
        for sub, r in (bd.get("servicios_por_ambiente") or {}).items():
            for srv, v in r.items():
                if (origen.get(f"{sub}.{srv}") or {}).get("valor") != v:
                    out.setdefault(sub, {})[srv] = v
    return out


async def crear_hermanos_de_plano(
    db, quote, bd: dict, cols: dict, context: dict, pedidos: list[str], *, build_context, detect_questions, cfg: dict,
) -> tuple[dict, dict, dict, int]:
    """El presupuesto actual queda con el primer material; los demás se crean (o actualizan) como hijos.

    Devuelve (bd, cols, context, cantidad de presupuestos) del actual. Todo se arma antes de tocar la base: si algo
    falla, quien llama guarda la lectura sin repartir. No hace commit."""
    from sqlalchemy import select

    from app.modules.quote_engine.despiece_summary import cargar_patas_escritas
    from app.modules.quote_engine.reparto_plano import (
        AVISO, mismo_material, recortar_lectura, recortar_servicios, repartir,
    )

    # candado sobre la raíz: un doble envío no duplica hijos
    await db.execute(select(Quote.id).where(Quote.id == quote.id).with_for_update())
    previos = await hijos_del_plano(db, quote.id)
    otros = (await db.execute(select(Quote.id).where(Quote.parent_quote_id == quote.id))).scalars().all()
    ajeno = bool(quote.parent_quote_id) or len(otros) > len(previos)  # ya es parte de otro pedido
    elegido = cols.get("material") or ("material" not in cols and quote.material)
    de_plano = (quote.quote_breakdown or {}).get("datos_origen") or {}
    elegido = elegido and elegido != (bd.get("datos_origen") or {}).get("material") and elegido != de_plano.get("material")
    dual = bd["dual_read_result"]
    grupos, avisar = ([], False) if ajeno or elegido else repartir(dual, pedidos)

    bd, cols = dict(bd), dict(cols)
    bd.pop("reparto_plano", None)
    if (bd.get("ambiente") or {}).get("clave") == "plano":
        bd.pop("ambiente")
        amb = ambiente_de_plano(dual)
        if amb:
            bd["ambiente"] = amb
    if avisar and dual.get("sectores"):
        dual = dict(dual)
        dual["sectores"] = [dict(s) for s in dual["sectores"]]
        dual["sectores"][0]["ambiguedades"] = [*(dual["sectores"][0].get("ambiguedades") or []),
                                               {"tipo": "REVISION", "texto": AVISO}]
        bd["dual_read_result"] = dual
    if len(grupos) == 1:  # un solo material en todos los ambientes: un presupuesto, como siempre
        cols["material"] = grupos[0][0]
        bd["datos_origen"] = {**(bd.get("datos_origen") or {}), "material": grupos[0][0]}
    if len(grupos) < 2:
        for h in previos:
            await db.delete(h)
        return bd, cols, context, 1

    orden = [str(s.get("tipo")) for s in dual["sectores"]]
    raiz_claves = set(grupos[0][1])
    analysis = context.get("_brief_analysis_raw") if isinstance(context, dict) else None
    armados: list[tuple[str, dict, dict, dict]] = []
    for i, (material, claves) in enumerate(grupos):
        qbd = {k: copy.deepcopy(v) for k, v in bd.items() if i == 0 or k not in _NO_SE_COPIAN}
        qcols = dict(cols)
        card = recortar_lectura(dual, claves)
        qbd["dual_read_result"] = card
        recortar_servicios(qbd, qcols, claves)
        qcols["material"] = material
        qbd["datos_origen"] = {**(bd.get("datos_origen") or {} if i == 0 else {}), "material": material}
        qbd["ambiente"] = {**_GRUPO_PLANO, "orden_material": i}
        qbd["reparto_plano"] = {"ambientes": orden, "material": material, "materiales": [g[0] for g in grupos]}
        # True = este no cobra flete. La raíz y sus alternativas (comparten ambiente) llevan el suyo;
        # el que solo suma ambientes lo cobra en la raíz.
        card["flete_en_principal"] = bool(i) and not (raiz_claves & set(claves))
        preguntas = detect_questions(card, material)
        card.pop("pending_questions", None)
        if preguntas:
            card["pending_questions"] = preguntas
        cargar_patas_escritas(card, pedidos)
        ctx_quote = {
            "client_name": qcols.get("client_name") or quote.client_name, "project": qcols.get("project") or quote.project,
            "material": material, "localidad": qcols.get("localidad") or quote.localidad, "is_building": quote.is_building,
        }
        if analysis is not None:
            qcontext = await build_context("", ctx_quote, card, cfg, analysis=analysis)
        else:
            qcontext = _contexto_con_material(context, material)
        qbd["context_analysis_pending"] = qcontext
        armados.append((material, qbd, qcols, qcontext))

    libres = list(previos)
    for material, qbd, qcols, qcontext in armados[1:]:
        qbd.setdefault("brief_original", "\n".join(pedidos))
        valores = dict(
            client_name=qcols.get("client_name") or quote.client_name or "", project=qcols.get("project") or quote.project or "",
            material=material, localidad=qcols.get("localidad") or quote.localidad, pileta=qcols.get("pileta"),
            anafe=bool(qcols.get("anafe")), client_phone=quote.client_phone, client_email=quote.client_email,
            is_building=quote.is_building, quote_breakdown=qbd,
            messages=[{"role": "user", "content": [{"type": "text", "text": qbd["brief_original"]}]},
                      {"role": "assistant",
                       "content": f"__CONTEXT_ANALYSIS__{json.dumps(qcontext, ensure_ascii=False)}"}],
        )
        previo = next((h for h in libres if mismo_material(h.material, material)), None)
        if previo:
            libres.remove(previo)
            for k, v in valores.items():
                setattr(previo, k, v)
        else:
            db.add(Quote(id=str(uuid.uuid4()), status=QuoteStatus.DRAFT, source=quote.source or "operator",
                         parent_quote_id=quote.id, quote_kind="obra_material", **valores))
    for h in libres:
        await db.delete(h)
    _m, rbd, rcols, rcontext = armados[0]
    return rbd, rcols, rcontext, len(armados)
