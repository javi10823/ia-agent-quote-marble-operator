"""El pedido del Paso 2 «por ambiente»: lo que la pantalla necesita, armado con lógica pura.

Un pedido es el grupo de presupuestos que salieron de un mismo brief (hermanos del splitter, «mismas piezas» y opciones
de material). Cada presupuesto guarda `bd["ambiente"]` = {clave, etiqueta, orden, orden_material}: el ambiente del
pedido al que pertenece (un ambiente puede tener varios materiales). La pantalla tiene un RIEL DE AMBIENTES: cada paso
es un ambiente de `ambientes_del_quote` (cocina, isla, baño…); si la isla viaja en el mismo presupuesto que la cocina,
comparte con ella los mismos presupuestos (y las mismas letras), pero tiene sus propias dudas.

Nada de reglas de negocio acá: sinónimos, servicios, opciones, borde y plantilla de la obra salen de la config.
Funciones puras: reciben los presupuestos ya cargados y no tocan la base ni llaman a modelos.
"""
from __future__ import annotations

import re
from typing import Any

from app.modules.quote_engine.context_requirements import (
    _vacio, ambientes_del_quote, anafe_por_ambiente, contexto_desde_quote, contexto_por_ambiente_config, faltantes,
    modo_por_ambiente, obra_por_defecto, vista_por_ambientes_activa,
)

SERVICIOS = ("pileta", "zocalo", "anafe")


def letra(i: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def ambiente_de(q: Any) -> dict | None:
    """`bd["ambiente"]` del presupuesto, o None si es de antes del cambio (esos siguen con la pantalla vieja)."""
    a = ((getattr(q, "quote_breakdown", None) or {}).get("ambiente"))
    return a if isinstance(a, dict) and a.get("clave") else None


def _clave_orden(q: Any) -> tuple:
    a = ambiente_de(q) or {}
    return (int(a.get("orden") or 0), int(a.get("orden_material") or 0), getattr(q, "created_at", None) is None,
            str(getattr(q, "created_at", "") or ""), str(q.id))


def ordenar(quotes: list[Any]) -> list[Any]:
    """Por orden del ambiente, después orden del material y después `created_at`. El id solo desempata: es un UUID,
    ordenar por él mezclaba las letras de un pedido a otro."""
    return sorted(quotes, key=_clave_orden)


def _sufijo(clave: str) -> str:
    m = re.search(r"-(\d+)$", clave or "")
    return m.group(0) if m else ""


def _base(clave: str) -> str:
    return re.sub(r"-\d+$", "", clave or "")


def _num(campo: Any) -> float | None:
    v = campo.get("valor") if isinstance(campo, dict) else campo
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _piezas_de(bd: dict, sector_ids: list) -> list[dict]:
    out: list[dict] = []
    for sec in ((bd.get("dual_read_result") or {}).get("sectores")) or []:
        if not isinstance(sec, dict) or sec.get("id") not in sector_ids:
            continue
        for t in sec.get("tramos") or []:
            largo, ancho = _num(t.get("largo_m")), _num(t.get("ancho_m"))
            # una pieza con el m² declarado (planilla) no tiene «falta la medida» aunque no traiga el ancho
            out.append({"descripcion": str(t.get("descripcion") or ""), "largo_m": largo, "ancho_m": ancho,
                        "falta_medida": not largo or not (ancho or _num(t.get("m2")))})
        for nombre in sec.get("piezas_sin_medida") or []:
            out.append({"descripcion": str(nombre), "largo_m": None, "ancho_m": None, "falta_medida": True})
    return out


def _opciones_de(servicio: str, sub: str) -> list[str]:
    cfg = contexto_por_ambiente_config()
    ops = list(((cfg.get("dudas") or {}).get(servicio) or {}).get("opciones") or [])
    excluir = {str(x).lower() for x in (((cfg.get("opciones_por_ambiente") or {}).get(sub) or {}).get(servicio) or {}).get("excluir") or []}
    return [o for o in ops if str(o).lower() not in excluir]


def _valor_duda(servicio: str, v: Any) -> str | None:
    if _vacio(v):
        return None
    if servicio == "anafe":
        return "Sí" if (v is True or str(v).strip().lower() in ("sí", "si", "true", "1")) else "No"
    return str(v)


def servicios_de(sub: str, spec_servicios: list[str]) -> list[str]:
    """Qué se le pregunta a un ambiente: sus servicios (config) y, si está en `borde_en`, el borde."""
    cfg = contexto_por_ambiente_config()
    out = [s for s in spec_servicios if s in SERVICIOS]
    if sub in [str(x) for x in cfg.get("borde_en") or []]:
        out.append("borde")
    return out


def contexto_efectivo(q: Any) -> dict:
    """Contexto del presupuesto como lo ve `faltantes()` en la vista por ambiente.

    Lo contestado por ambiente vive en `servicios_por_ambiente[sub]`. Con un solo ambiente, `faltantes()` mira la
    pileta, el zócalo y el anafe «globales»: acá se arman desde esa respuesta, y lo que ese ambiente no pregunta
    (el zócalo de una isla sola) queda como «no lleva» en vez de bloquear para siempre."""
    ctx = contexto_desde_quote(q)
    ambientes = ctx.get("_ambientes") or []
    spa = ctx.get("servicios_por_ambiente") or {}
    if not ambientes:
        return ctx
    if not modo_por_ambiente(ambientes):
        a = ambientes[0]
        r = spa.get(a["clave"]) or {}
        for srv in ("pileta", "zocalo"):
            if srv not in a["servicios"]:
                ctx[srv] = ctx.get(srv) if not _vacio(ctx.get(srv)) else "No lleva"
            elif not _vacio(r.get(srv)):
                ctx[srv] = r[srv]
        if "anafe" in a["servicios"]:
            if r.get("anafe") is not None:
                ctx["anafe"] = bool(r["anafe"])
        elif ctx.get("anafe") is None:
            ctx["anafe"] = False
    elif not anafe_por_ambiente(ambientes):
        con_anafe = [a for a in ambientes if "anafe" in a["servicios"]]
        if len(con_anafe) == 1 and (spa.get(con_anafe[0]["clave"]) or {}).get("anafe") is not None:
            ctx["anafe"] = bool(spa[con_anafe[0]["clave"]]["anafe"])
        elif not con_anafe and ctx.get("anafe") is None:
            ctx["anafe"] = False
    return ctx


def _material(q: Any, ambiente: dict | None) -> dict:
    """Estado del material de un presupuesto: ok | elegir | no_en_catalogo."""
    from app.modules.quote_engine.context_requirements import _material_valido, _parece_lista_o_descripcion
    from app.modules.quote_engine.material_resolver import resolver_material

    mat = (getattr(q, "material", None) or "").strip()
    nota = None
    if not mat:
        return {"estado": "elegir", "opciones": [], "nota": "Falta elegir el material."}
    r = resolver_material(mat)
    opciones = [c["nombre"] for c in r["candidatos"]]
    if (ambiente or {}).get("elegir_material"):
        return {"estado": "elegir", "opciones": opciones,
                "nota": "El pedido dice «dos opciones»: elegí el material de este presupuesto."}
    if r["confiable"]:
        if not r["exacto"] and r["nombre"]:
            nota = f"Leí «{mat}» y es el del catálogo más parecido."
        return {"estado": "ok", "opciones": [], "nota": nota}
    if opciones:
        return {"estado": "elegir", "opciones": opciones, "nota": f"No sé cuál es «{mat}»: elegí uno de los más parecidos."}
    if _parece_lista_o_descripcion(mat) or not _material_valido(mat):
        return {"estado": "no_en_catalogo", "opciones": [], "nota": f"«{mat}» no está en el catálogo."}
    return {"estado": "ok", "opciones": [], "nota": None}


def _origen_obra(q: Any, valor: str, localidad: str | None) -> str:
    bd = getattr(q, "quote_breakdown", None) or {}
    src = bd.get("project_source")
    if src == "edited":
        return "editado"
    if not valor or (src == "inferred" and valor == obra_por_defecto(getattr(q, "client_name", None), localidad)):
        return "cliente_localidad"
    return "brief"


def armar_pedido(quotes: list[Any], raiz_id: str) -> dict:
    """GET /quotes/{id}/pedido de un pedido con `bd["ambiente"]`. `quotes` = todos los presupuestos del pedido."""
    con = ordenar([q for q in quotes if ambiente_de(q)])
    sin = [q.id for q in quotes if not ambiente_de(q)]
    letras = {q.id: letra(i) for i, q in enumerate(con)}
    cfg = contexto_por_ambiente_config()
    grupos: dict[str, list[Any]] = {}
    for q in con:
        grupos.setdefault(ambiente_de(q)["clave"], []).append(q)

    # ── presupuestos (una vez por Quote) ──
    info_q: dict[str, dict] = {}
    for q in con:
        amb = ambiente_de(q)
        mat = _material(q, amb)
        bd = q.quote_breakdown or {}
        piezas_q = [p for a in ambientes_del_quote(bd) for p in _piezas_de(bd, a["sector_ids"])]
        falt = [{"code": f["code"], "campo": f.get("campo"), "ambiente": f.get("ambiente"), "mensaje": f["mensaje"]}
                for f in faltantes(contexto_efectivo(q))["faltantes"]]
        for p in piezas_q:
            if p["falta_medida"]:
                falt.append({"code": "falta_medida", "campo": "medidas", "ambiente": amb["clave"],
                             "mensaje": f"Falta la medida de {p['descripcion']}"})
        info_q[q.id] = {
            "id": q.id, "letra": letras[q.id], "material": getattr(q, "material", None) or None,
            "material_estado": mat["estado"], "opciones_material": mat["opciones"], "nota": mat["nota"],
            "estado": "listo" if not falt and mat["estado"] == "ok" else "faltan_datos",
            "confirmado": bool(bd.get("verified_context_analysis")),
            "faltantes": falt,
        }

    # ── ambientes del riel: un paso por ambiente de cada grupo ──
    entradas: list[dict] = []
    usadas: set[str] = set()
    for gclave, qs in sorted(grupos.items(), key=lambda kv: _clave_orden(kv[1][0])):
        primero = qs[0]
        gamb = ambiente_de(primero)
        bd0 = primero.quote_breakdown or {}
        subs = ambientes_del_quote(bd0)
        if not subs:
            subs = [{"clave": _base(gclave), "etiqueta": gamb.get("etiqueta") or gclave.title(), "servicios": ["pileta", "zocalo"],
                     "sector_ids": [], "piezas": []}]
        principal = next((s for s in subs if s["clave"] == _base(gclave)), subs[0])
        subs = [principal] + [s for s in subs if s is not principal]
        for s in subs:
            es_principal = s is principal
            clave = gclave if es_principal else f"{s['clave']}{_sufijo(gclave)}"
            n = 2
            while clave in usadas:
                clave = f"{s['clave']}{_sufijo(gclave)}-{n}"
                n += 1
            usadas.add(clave)
            etiqueta = (gamb.get("etiqueta") if es_principal and gamb.get("etiqueta") else s["etiqueta"])
            piezas = _piezas_de(bd0, s["sector_ids"])
            dudas = []
            for srv in servicios_de(s["clave"], s["servicios"]):
                valor = None
                for q in qs:  # el primero que lo contestó
                    valor = _valor_duda(srv, ((q.quote_breakdown or {}).get("servicios_por_ambiente") or {}).get(s["clave"], {}).get(srv))
                    if valor is not None:
                        break
                dudas.append({
                    "id": f"{clave}.{srv}", "sub_ambiente": s["clave"], "sub_etiqueta": s["etiqueta"], "servicio": srv,
                    "etiqueta": ((cfg.get("dudas") or {}).get(srv) or {}).get("etiqueta") or srv.title(),
                    "opciones": _opciones_de(srv, s["clave"]), "valor": valor,
                })
            pres = [info_q[q.id] for q in qs]
            pend = (sum(1 for d in dudas if d["valor"] is None) + sum(1 for p in piezas if p["falta_medida"])
                    + (sum(1 for p in pres if p["material_estado"] != "ok") if es_principal else 0))
            entradas.append({
                "clave": clave, "grupo": gclave, "sub_ambiente": s["clave"], "etiqueta": etiqueta,
                "orden": len(entradas) + 1, "grupo_orden": int(gamb.get("orden") or 0),
                "comparte_con": None if es_principal else {"clave": gclave, "etiqueta": principal["etiqueta"]},
                "pendientes": pend, "piezas": piezas, "dudas": dudas, "presupuestos": pres,
            })

    # ── datos generales: salen del primer presupuesto (a todos se les guarda igual) ──
    p0 = con[0] if con else None
    datos: dict = {}
    datos_pend: list[str] = []
    if p0 is not None:
        bd = p0.quote_breakdown or {}
        loc = getattr(p0, "localidad", None) or bd.get("localidad")
        proyecto = (getattr(p0, "project", None) or "").strip()
        contacto = " · ".join(x for x in (getattr(p0, "client_phone", None), getattr(p0, "client_email", None)) if x) or None
        datos = {
            "cliente": getattr(p0, "client_name", None) or None, "contacto": contacto, "localidad": loc or None,
            "plazo": bd.get("plazo") or bd.get("delivery_days") or None,
            "obra": {"valor": proyecto, "origen": _origen_obra(p0, proyecto, loc)},
            "obra_plantilla": str(cfg.get("obra_por_defecto") or ""),
        }
        codes = {f["code"] for f in faltantes(contexto_efectivo(p0))["faltantes"]}
        for code, nombre in (("falta_client_name", "cliente"), ("falta_project", "obra"),
                             ("falta_localidad", "localidad"), ("localidad_sin_flete", "localidad")):
            if code in codes and nombre not in datos_pend:
                datos_pend.append(nombre)
    datos["pendientes"] = datos_pend

    return {
        "vista": "nueva", "llave": vista_por_ambientes_activa(), "raiz_id": raiz_id,
        "pendientes_total": sum(e["pendientes"] for e in entradas) + len(datos_pend),
        "datos": datos, "ambientes": entradas, "sin_ambiente": sin,
    }
