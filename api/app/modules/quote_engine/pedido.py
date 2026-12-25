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

from app.modules.quote_engine.pileta_tipo import es_integrada
from app.modules.quote_engine.context_requirements import (
    _vacio, ambientes_del_quote, anafe_por_ambiente, contexto_desde_quote, contexto_por_ambiente_config, faltantes,
    modo_por_ambiente, obra_por_defecto, olvidar_variante, pieza_sin_borde, vista_por_ambientes_activa,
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
    # quitar «Integrada» quita también sus variantes («Integrada a 45»)
    return [o for o in ops if str(o).lower() not in excluir and not ("integrada" in excluir and es_integrada(o))]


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
    if valor and (bd.get("datos_origen") or {}).get("project") == valor:
        return "plano"
    if not valor or src == "inferred":  # la armó el sistema (plantilla) o todavía no hay: nunca «del brief»
        return "cliente_localidad"
    return "brief"  # el brief trae «Obra:»


def _reparto(q: Any) -> dict | None:
    """`bd["reparto_plano"]`: presupuestos de un plano, uno por material, cada uno con SUS ambientes."""
    return (getattr(q, "quote_breakdown", None) or {}).get("reparto_plano")


def _claves_de(q: Any) -> list[str]:
    return [a["clave"] for a in ambientes_del_quote(getattr(q, "quote_breakdown", None) or {})]


def _pasos_del_reparto(qs: list[Any]) -> list[tuple]:
    """[(clave, etiqueta, ambiente, presupuestos que lo tienen)]: un paso por ambiente del plano, en su orden."""
    vistos: dict[str, dict] = {}
    for q in qs:
        for a in ambientes_del_quote(q.quote_breakdown or {}):
            vistos.setdefault(a["clave"], a)
    orden = (_reparto(qs[0]) or {}).get("ambientes") or []
    return [(c, vistos[c]["etiqueta"], vistos[c], [q for q in qs if c in _claves_de(q)])
            for c in sorted(vistos, key=lambda c: orden.index(c) if c in orden else len(orden))]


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
            "material_estado": mat["estado"], "opciones_material": mat["opciones"],
            "nota": "Leído del plano" if mat["estado"] == "ok" and q.material == (bd.get("datos_origen") or {}).get("material")
            and q.material else mat["nota"],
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
        de_plano = bool(_reparto(primero))
        pasos: list[tuple] = []  # (clave, etiqueta, ambiente, presupuestos, comparte_con, cuenta material)
        if de_plano:
            pasos = [(c, e, s, qs_s, None, True) for c, e, s, qs_s in _pasos_del_reparto(qs)]
            usadas.update(p[0] for p in pasos)
        else:
            subs = ambientes_del_quote(primero.quote_breakdown or {})
            if not subs:
                subs = [{"clave": _base(gclave), "etiqueta": gamb.get("etiqueta") or gclave.title(),
                         "servicios": ["pileta", "zocalo"], "sector_ids": [], "piezas": []}]
            principal = next((s for s in subs if s["clave"] == _base(gclave)), subs[0])
            for s in [principal] + [s for s in subs if s is not principal]:
                es_principal = s is principal
                clave = gclave if es_principal else f"{s['clave']}{_sufijo(gclave)}"
                n = 2
                while clave in usadas:
                    clave = f"{s['clave']}{_sufijo(gclave)}-{n}"
                    n += 1
                usadas.add(clave)
                etiqueta = (gamb.get("etiqueta") if es_principal and gamb.get("etiqueta") else s["etiqueta"])
                comparte = None if es_principal else {"clave": gclave, "etiqueta": principal["etiqueta"]}
                pasos.append((clave, etiqueta, s, qs, comparte, es_principal))
        contados: set[str] = set()  # cada material sin elegir se cuenta una sola vez
        for clave, etiqueta, s, qs_paso, comparte, cuenta in pasos:
            bd0 = qs_paso[0].quote_breakdown or {}
            ids = next((a["sector_ids"] for a in ambientes_del_quote(bd0) if a["clave"] == s["clave"]), s["sector_ids"])
            piezas = _piezas_de(bd0, ids)
            dudas = []
            for srv in servicios_de(s["clave"], s["servicios"]):
                valor = None
                for q in qs_paso:  # el primero que lo contestó
                    valor = _valor_duda(srv, ((q.quote_breakdown or {}).get("servicios_por_ambiente") or {}).get(s["clave"], {}).get(srv))
                    if valor is not None:
                        break
                leido = next((o for q in qs_paso if (o := ((q.quote_breakdown or {}).get("servicios_origen") or {}).get(f"{s['clave']}.{srv}"))
                              and _valor_duda(srv, o.get("valor")) == valor), None)  # si el operador la cambió, ya no es «leída»
                dudas.append({
                    **({"origen": leido["de"], "aviso": leido.get("aviso")} if leido else {}),
                    "id": f"{clave}.{srv}", "sub_ambiente": s["clave"], "sub_etiqueta": s["etiqueta"], "servicio": srv,
                    "etiqueta": ((cfg.get("dudas") or {}).get(srv) or {}).get("etiqueta") or srv.title(),
                    "opciones": _opciones_de(srv, s["clave"]), "valor": valor,
                })
            pres = [info_q[q.id] for q in qs_paso]
            sin_material = [p["id"] for p in pres if cuenta and p["material_estado"] != "ok" and p["id"] not in contados]
            contados.update(sin_material)
            pend = (sum(1 for d in dudas if d["valor"] is None) + sum(1 for p in piezas if p["falta_medida"])
                    + len(sin_material))
            entradas.append({
                "clave": clave, "grupo": gclave, "sub_ambiente": s["clave"], "etiqueta": etiqueta,
                "orden": len(entradas) + 1, "grupo_orden": int(gamb.get("orden") or 0),
                "comparte_con": comparte, **({"sin_agregar_material": True} if de_plano else {}),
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
            "localidad_por_defecto": bool(loc) and bd.get("localidad_source") == "defecto",
            "plazo": bd.get("plazo") or bd.get("delivery_days") or None,
            "obra": {"valor": proyecto, "origen": _origen_obra(p0, proyecto, loc)},
            "obra_plantilla": str(cfg.get("obra_por_defecto") or ""),
            "cliente_del_plano": bool((bd.get("datos_origen") or {}).get("client_name"))
            and bd["datos_origen"]["client_name"] == getattr(p0, "client_name", None),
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


# ═══ Escrituras del borrador (PATCH / materiales / DELETE / medidas) ═══
# Todo lo que sigue es lógica pura sobre los presupuestos ya cargados: devuelve los cambios y el router los guarda.
# Regla de oro: lo contestado en un ambiente se escribe SOLO en los presupuestos de ese ambiente del pedido.
# Nunca por la clave de la config («bano») hacia otros ambientes: dos baños no se pisan.


class PedidoError(Exception):
    """Error de validación del pedido: `code` y `status` HTTP para el router."""

    def __init__(self, code: str, status: int = 422, **extra: Any):
        super().__init__(code)
        self.code, self.status, self.extra = code, status, extra


def entrada_de(pedido: dict, clave: str) -> dict:
    ent = next((a for a in pedido.get("ambientes") or [] if a["clave"] == clave), None)
    if ent is None:
        raise PedidoError("ambiente_no_encontrado", 404, clave=clave)
    return ent


def quotes_del_grupo(quotes: list[Any], grupo: str) -> list[Any]:
    return ordenar([q for q in quotes if (ambiente_de(q) or {}).get("clave") == grupo])


def _bool_anafe(v: Any) -> bool:
    return v is True or str(v).strip().lower() in ("sí", "si", "true", "1")


def validar_respuestas(entrada: dict, respuestas: dict) -> dict:
    """Respuestas de un ambiente → lo que se guarda en `servicios_por_ambiente[sub]`. None borra la respuesta.

    Solo se aceptan las dudas que el ambiente pregunta y valores de sus opciones (config)."""
    dudas = {d["servicio"]: d for d in entrada["dudas"]}
    out: dict = {}
    for srv, v in respuestas.items():
        if srv not in dudas:
            raise PedidoError("duda_no_corresponde", 422, campo=srv, ambiente=entrada["clave"])
        if v is None or (isinstance(v, str) and not v.strip()):
            out[srv] = None
            continue
        if srv == "anafe":
            if not (isinstance(v, bool) or str(v).strip().lower() in ("sí", "si", "no", "true", "false")):
                raise PedidoError("respuesta_invalida", 422, campo=srv, valor=v)
            out[srv] = _bool_anafe(v)
            continue
        # lo leído del plano puede no estar en las opciones (Johnson, 8 cm): repetirlo vale
        ops = {str(o).lower(): o for o in [*dudas[srv]["opciones"], dudas[srv].get("valor")] if o}
        if str(v).strip().lower() not in ops:
            raise PedidoError("respuesta_invalida", 422, campo=srv, valor=v, opciones=list(ops.values()))
        out[srv] = ops[str(v).strip().lower()]
    return out


def congelado(q: Any) -> bool:
    """Un presupuesto ya validado o enviado no se recalcula ni se edita desde el Paso 2 (como `puede_borrarse`)."""
    return str(getattr(getattr(q, "status", None), "value", getattr(q, "status", ""))) in ("validated", "sent")


def _avisar_congelados(ids: list[str]) -> None:
    if ids:
        raise PedidoError("presupuesto_generado", 409, presupuestos=ids,
                          mensaje="Ese cambio afectaría a presupuestos ya generados o enviados: no se tocan.")


def aplicar_respuestas(quotes: list[Any], entrada: dict, respuestas: dict) -> dict[str, dict]:
    """Escribe las respuestas en `servicios_por_ambiente[sub]` de los presupuestos del GRUPO de la entrada.

    Devuelve {quote_id: nuevo quote_breakdown}; los de otros ambientes no se tocan."""
    nuevos = validar_respuestas(entrada, respuestas)
    sub = entrada["sub_ambiente"]
    cambios: dict[str, dict] = {}
    bloqueados: list[str] = []
    for q in quotes_del_grupo(quotes, entrada["grupo"]):
        if _reparto(q) and sub not in _claves_de(q):
            continue
        bd = dict(q.quote_breakdown or {})
        spa = {k: dict(v) for k, v in (bd.get("servicios_por_ambiente") or {}).items() if isinstance(v, dict)}
        actual = spa.setdefault(sub, {})
        for k, v in nuevos.items():
            if v is None:
                actual.pop(k, None)
            else:
                actual[k] = v
        if not actual:
            spa.pop(sub, None)
        if congelado(q):
            if spa != {k: v for k, v in ((q.quote_breakdown or {}).get("servicios_por_ambiente") or {}).items() if isinstance(v, dict)}:
                bloqueados.append(q.id)
            continue
        antes = ((bd.get("servicios_por_ambiente") or {}).get(sub) or {}).get("pileta")
        bd["servicios_por_ambiente"] = spa
        if antes != actual.get("pileta"):
            olvidar_variante(bd)
        cambios[q.id] = bd
    _avisar_congelados(bloqueados)
    return cambios


def fusionar_respuestas(base: dict, bd: dict, original: dict | None) -> None:
    """Suma a `base` lo contestado en otro ambiente del mismo presupuesto. Modifica `base`."""
    antes = (original or {}).get("servicios_por_ambiente") or {}
    nuevas = {k: r for k, r in bd["servicios_por_ambiente"].items() if r != antes.get(k)}  # las otras pisarían lo de `base`
    base["servicios_por_ambiente"] = {**(base.get("servicios_por_ambiente") or {}), **nuevas}
    if any((r or {}).get("pileta") != (antes.get(k) or {}).get("pileta") for k, r in nuevas.items()):
        olvidar_variante(base)


def aplicar_datos(quotes: list[Any], datos: dict) -> dict[str, dict]:
    """Datos generales del pedido → columnas y breakdown de TODOS los presupuestos con ambiente.

    Devuelve {quote_id: {"cols": {...}, "bd": {...}}}. La obra: si la escribe el operador queda «editada» (o «de la
    plantilla» si es exactamente `{cliente} - {localidad}`); si no la tocó y venía de la plantilla, se recalcula con el
    cliente y la localidad nuevos."""
    out: dict[str, dict] = {}
    bloqueados: list[str] = []
    for q in ordenar([q for q in quotes if ambiente_de(q)]):
        bd = dict(q.quote_breakdown or {})
        cols: dict = {}
        cliente_actual = getattr(q, "client_name", None)
        loc_actual = getattr(q, "localidad", None) or bd.get("localidad")
        if datos.get("cliente") is not None:
            cols["client_name"] = str(datos["cliente"]).strip()
        if datos.get("telefono") is not None:
            cols["client_phone"] = str(datos["telefono"]).strip() or None
        if datos.get("email") is not None:
            cols["client_email"] = str(datos["email"]).strip() or None
        if datos.get("localidad") is not None:
            loc = str(datos["localidad"]).strip()
            cols["localidad"] = loc or None
            bd["localidad"] = loc
            bd.pop("localidad_source", None)
        if datos.get("plazo") is not None:
            bd["plazo"] = str(datos["plazo"]).strip()
            if bd.get("delivery_days"):
                bd["delivery_days"] = bd["plazo"]  # no queda el plazo viejo al lado del nuevo
        cliente_nuevo = cols.get("client_name", cliente_actual)
        loc_nueva = cols["localidad"] if "localidad" in cols else loc_actual
        obra = datos.get("obra")
        if obra is not None:
            valor = str(obra.get("valor") if isinstance(obra, dict) else obra or "").strip()
            origen = obra.get("origen") if isinstance(obra, dict) else "editado"
            bd["project_source"] = ("inferred" if origen == "cliente_localidad" and valor == obra_por_defecto(cliente_nuevo, loc_nueva)
                                    else "edited")
            cols["project"] = valor
        elif ("client_name" in cols or "localidad" in cols) and bd.get("project_source") == "inferred":
            # una obra inferida la armó el sistema, no el operador: se recalcula con la plantilla («Javi test - Rosario»)
            nueva = obra_por_defecto(cliente_nuevo, loc_nueva)
            if nueva:
                cols["project"] = nueva
        if congelado(q):  # solo cuenta lo que de verdad cambiaría: reenviar los mismos datos no es un cambio
            if any(getattr(q, k, None) != v for k, v in cols.items()) or bd.get("plazo") != (q.quote_breakdown or {}).get("plazo"):
                bloqueados.append(q.id)
            continue
        out[q.id] = {"cols": cols, "bd": bd}
    _avisar_congelados(bloqueados)
    return out


def siguiente_orden_material(quotes: list[Any], grupo: str) -> int:
    return max([int((ambiente_de(q) or {}).get("orden_material") or 0) for q in quotes_del_grupo(quotes, grupo)] + [-1]) + 1


def materiales_a_copiar(quotes: list[Any], origen: str, destino: str) -> list[str]:
    """Materiales del ambiente `origen` que el ambiente `destino` todavía no tiene («Usar los de…» AGREGA los que faltan).

    Los presupuestos que todavía tienen que elegir su material no se copian: no hay nada que copiar."""
    from app.modules.quote_engine.text_parser import _same_material

    propios = [q.material for q in quotes_del_grupo(quotes, destino) if q.material]
    out: list[str] = []
    for q in quotes_del_grupo(quotes, origen):
        if not q.material or (ambiente_de(q) or {}).get("elegir_material"):
            continue
        if any(_same_material(q.material, y) for y in propios + out):
            continue
        out.append(q.material)
    return out


def nueva_raiz(restantes: list[Any]) -> Any | None:
    """Si se borra la raíz del pedido, la más vieja de las que quedan pasa a ser la raíz."""
    if not restantes:
        return None
    return min(restantes, key=lambda q: (getattr(q, "created_at", None) is None, str(getattr(q, "created_at", "") or ""), str(q.id)))


def puede_borrarse(quotes: list[Any], qid: str) -> Any:
    """El presupuesto a borrar, o PedidoError. Nunca el último de su ambiente; nunca uno ya generado o enviado."""
    q = next((x for x in quotes if x.id == qid), None)
    if q is None:
        raise PedidoError("presupuesto_no_encontrado", 404)
    amb = ambiente_de(q)
    if amb is None:
        raise PedidoError("presupuesto_sin_ambiente", 409)
    if str(getattr(getattr(q, "status", None), "value", getattr(q, "status", ""))) in ("validated", "sent"):
        raise PedidoError("presupuesto_generado", 409)
    if len(quotes_del_grupo(quotes, amb["clave"])) <= 1:
        raise PedidoError("ultimo_del_ambiente", 409, ambiente=amb["clave"])
    if _reparto(q):
        for c in _claves_de(q):
            if not any(x.id != qid and c in _claves_de(x) for x in quotes_del_grupo(quotes, amb["clave"])):
                raise PedidoError("ultimo_del_ambiente", 409, ambiente=c)
    return q


def completar_medida(quotes: list[Any], entrada: dict, descripcion: str, largo_mm: float, ancho_mm: float) -> dict[str, dict]:
    """«Falta la medida» → se carga largo × ancho en cada presupuesto del ambiente (todos llevan las mismas piezas).

    La pieza sale de `piezas_sin_medida` y entra como tramo al sector de ESE ambiente. Devuelve {quote_id: bd nuevo}."""
    import copy

    from app.modules.quote_engine.piece_edit import add_piece

    if not (largo_mm and largo_mm > 0 and ancho_mm and ancho_mm > 0):
        raise PedidoError("medida_invalida", 422)
    pieza_ok = next((p for p in entrada["piezas"] if p["falta_medida"] and p["descripcion"].strip().lower() == descripcion.strip().lower()), None)
    if pieza_ok is None:
        raise PedidoError("pieza_sin_medida_no_encontrada", 404, descripcion=descripcion)
    nombre = pieza_ok["descripcion"]
    sub = entrada["sub_ambiente"]
    cambios: dict[str, dict] = {}
    for q in quotes_del_grupo(quotes, entrada["grupo"]):
        bd = copy.deepcopy(q.quote_breakdown or {})
        dr = bd.get("dual_read_result") or {}
        ids = next((a["sector_ids"] for a in ambientes_del_quote(bd) if a["clave"] == sub), None)
        sector = next((s for s in dr.get("sectores") or [] if isinstance(s, dict) and s.get("id") in (ids or [])), None)
        if sector is None or nombre not in (sector.get("piezas_sin_medida") or []):
            continue
        _id, err = add_piece({"sectores": [sector]}, {"type": "encimera", "label": nombre, "width_mm": largo_mm,
                                                       "depth_mm": ancho_mm, "quantity": 1})
        if err:
            raise PedidoError(err, 422)
        sector["piezas_sin_medida"] = [p for p in sector["piezas_sin_medida"] if p != nombre]
        if not sector["piezas_sin_medida"]:
            sector.pop("piezas_sin_medida")
        m2 = round(sum(float((t.get("m2") or {}).get("valor") or 0) for t in sector.get("tramos") or []), 2)
        sector["m2_total"] = {"valor": m2, "status": "CONFIRMADO", "opus": None, "sonnet": None}
        dr["sin_medida"] = [p for p in dr.get("sin_medida") or [] if p != nombre]
        if not dr["sin_medida"]:
            dr["m2_warning"] = None
            _quitar_aviso_sin_medida(bd)
        bd["dual_read_result"] = dr
        cambios[q.id] = bd
    return cambios


def _quitar_aviso_sin_medida(bd: dict) -> None:
    pend = bd.get("context_analysis_pending")
    if isinstance(pend, dict) and isinstance(pend.get("assumptions"), list):
        pend["assumptions"] = [a for a in pend["assumptions"] if not (isinstance(a, dict) and a.get("field") == "Piezas sin medida")]


def aviso_del_pedido(q: Any, familia: list[Any]) -> str:
    """Qué es ESTE presupuesto dentro del pedido, armado con su ambiente y los presupuestos hermanos reales.

    «Cocina + Isla en Silestone Blanco Norte. Otra opción de material: Granito Blanco Dallas. Otros ambientes del
    pedido: Baño (2 opciones).» Vacío si el presupuesto está solo en el pedido (o si no es de la vista por ambiente)."""
    amb = ambiente_de(q)
    if not amb:
        return ""
    con = ordenar([x for x in familia if ambiente_de(x)])
    if len(con) < 2:
        return ""

    def _mat(x: Any) -> str:
        m = (getattr(x, "material", None) or "").strip()
        if not m or (ambiente_de(x) or {}).get("elegir_material"):
            return ""
        return " ".join(w.capitalize() if w.isalpha() else w for w in m.split()) if m.isupper() else m

    def _nombres(x: Any) -> str:
        return " + ".join(a["etiqueta"] for a in ambientes_del_quote(x.quote_breakdown or {}))

    nombres = _nombres(q) or amb.get("etiqueta") or amb["clave"]
    if _reparto(q):
        resto = [f"{_nombres(x)} en {_mat(x)}" for x in con if x.id != q.id and _reparto(x)]
        base = f"{nombres} en {_mat(q)}" if _mat(q) else nombres
        return ". ".join([base] + (["Otros presupuestos del pedido: " + ", ".join(resto)] if resto else [])) + "."
    partes = [f"{nombres} en {_mat(q)}" if _mat(q) else nombres]
    otras = [m for x in con if x.id != q.id and (ambiente_de(x) or {})["clave"] == amb["clave"] and (m := _mat(x))]
    if otras:
        partes.append(("Otra opción de material: " if len(otras) == 1 else "Otras opciones de material: ") + ", ".join(otras))
    grupos: dict[str, list[Any]] = {}
    for x in con:
        if (ambiente_de(x) or {})["clave"] != amb["clave"]:
            grupos.setdefault(ambiente_de(x)["clave"], []).append(x)
    if grupos:
        etiquetas = [f"{ambiente_de(g[0]).get('etiqueta') or k}" + (f" ({len(g)} opciones)" if len(g) > 1 else "") for k, g in grupos.items()]
        partes.append("Otros ambientes del pedido: " + ", ".join(etiquetas))
    return ". ".join(partes) + "."


# ═══ Confirmar el pedido ═══

def _proxy(q: Any, cols: dict | None = None, bd: dict | None = None):
    """Copia liviana de un presupuesto con los cambios del borrador aplicados (sin tocar el original ni la base)."""
    from types import SimpleNamespace

    attrs = {c.name: getattr(q, c.name, None) for c in q.__table__.columns} if hasattr(q, "__table__") else dict(vars(q))
    attrs.update(cols or {})
    attrs["quote_breakdown"] = bd if bd is not None else dict(getattr(q, "quote_breakdown", None) or {})
    return SimpleNamespace(**attrs)


def proponer(quotes: list[Any], datos: dict | None, ambientes: list[dict] | None) -> list[Any]:
    """El pedido tal como quedaría con `datos` y las respuestas por ambiente del body, sin guardar nada.

    Devuelve copias (`_proxy`) de TODOS los presupuestos del pedido. Lanza PedidoError si una respuesta no vale."""
    cambios_cols: dict[str, dict] = {}
    cambios_bd: dict[str, dict] = {}
    if datos:
        for qid, c in aplicar_datos(quotes, datos).items():
            cambios_cols[qid], cambios_bd[qid] = c["cols"], c["bd"]
    if ambientes:
        base = [_proxy(q, cambios_cols.get(q.id), cambios_bd.get(q.id)) for q in quotes]
        pedido = armar_pedido(base, "")
        for a in ambientes:
            ent = entrada_de(pedido, a["clave"])
            for qid, bd in aplicar_respuestas(base, ent, a["respuestas"]).items():
                previo = cambios_bd.get(qid)
                if previo is None:
                    cambios_bd[qid] = bd
                else:
                    fusionar_respuestas(previo, bd, next(q.quote_breakdown for q in quotes if q.id == qid))
                for p in base:
                    if p.id == qid:
                        p.quote_breakdown = cambios_bd[qid]
    out = [_proxy(q, cambios_cols.get(q.id), cambios_bd.get(q.id)) for q in quotes]
    return _unificar_datos(out)


def _unificar_datos(prop: list[Any]) -> list[Any]:
    """Cliente, localidad, obra y plazo son del PEDIDO: si los presupuestos no coinciden (uno se completó antes que
    otro), valen los del primero. Así la obra queda igual en todos."""
    con = ordenar([p for p in prop if ambiente_de(p)])
    if len(con) < 2:
        return prop
    p0 = con[0]
    for p in con[1:]:
        for col in ("client_name", "localidad", "project"):
            if getattr(p0, col, None):
                setattr(p, col, getattr(p0, col))
        for k in ("project_source", "plazo", "delivery_days", "localidad"):
            if k in p0.quote_breakdown:
                p.quote_breakdown = {**p.quote_breakdown, k: p0.quote_breakdown[k]}
    return prop


def faltantes_del_pedido(pedido: dict) -> list[dict]:
    """Todo lo que impide confirmar: [{quote_id, letra, ambiente, campo, code, mensaje}], sin repetir.

    Una duda sin contestar, un material por elegir o fuera del catálogo, «Falta la medida» y los datos generales
    (cliente, obra, localidad) bloquean por igual. El borde se pregunta en los ambientes de `borde_en`: sin él tampoco."""
    entradas_de: dict[str, list[dict]] = {}
    for e in pedido["ambientes"]:
        for p in e["presupuestos"]:
            entradas_de.setdefault(p["id"], []).append(e)
    out: list[dict] = []
    vistos: set[tuple] = set()

    def _add(p: dict, ambiente: str, campo: str | None, code: str, mensaje: str) -> None:
        k = (p["id"], code, ambiente, campo)
        if k not in vistos:
            vistos.add(k)
            out.append({"quote_id": p["id"], "letra": p["letra"], "ambiente": ambiente, "campo": campo, "code": code, "mensaje": mensaje})

    for e in pedido["ambientes"]:
        for p in e["presupuestos"]:
            propias = entradas_de[p["id"]]
            for f in p["faltantes"]:
                if f["code"] in ("falta_client_name", "falta_project", "falta_localidad", "localidad_sin_flete"):
                    amb = "datos"
                else:
                    amb = next((x["clave"] for x in propias if x["sub_ambiente"] == f.get("ambiente")),
                               propias[0]["clave"] if f.get("campo") in SERVICIOS + ("medidas", "borde") else "datos")
                _add(p, amb, f.get("campo"), f["code"], f["mensaje"])
            if p["material_estado"] != "ok" and not any(f["campo"] == "material" for f in p["faltantes"]):
                _add(p, propias[0]["clave"], "material", "material_" + p["material_estado"], p["nota"] or "Falta elegir el material")
        for d in e["dudas"]:  # el borde con opción necesita el largo de una mesada: sin medida no se inventa el ml
            if d["servicio"] == "borde" and efecto_borde(d["valor"]) and not any(p["largo_m"] and not p["falta_medida"] and not pieza_sin_borde(p["descripcion"]) for p in e["piezas"]):
                for p in e["presupuestos"]:
                    _add(p, e["clave"], "borde", "falta_medida_borde",
                         f"Falta la medida de la mesada de {e['etiqueta'].lower()} para calcular los metros del {str(d['valor']).lower()}")
        for d in e["dudas"]:  # una duda sin contestar bloquea aunque `faltantes()` no la pida (el borde, el anafe de un quincho)
            if d["valor"] is None:
                for p in e["presupuestos"]:
                    _add(p, e["clave"], d["servicio"], f"falta_{d['servicio']}",
                         f"Falta indicar: {d['etiqueta'].lower()} de {e['etiqueta'].lower()}")
    return out


ORIGEN_BORDE = "paso2:borde"


def efecto_borde(valor: Any) -> str | None:
    """«Regrueso» → "regrueso"; «Frentín» / «Faldón» → "frentin"; «No lleva» o vacío → None. Sale de `borde_efectos`."""
    efectos = {str(k).lower(): v for k, v in (contexto_por_ambiente_config().get("borde_efectos") or {}).items()}
    return None if _vacio(valor) else efectos.get(str(valor).strip().lower())


def _alto_borde(marca: str) -> float:
    from app.core import company_config

    if marca == "regrueso":
        return company_config.regrueso_alto_m()
    return float(company_config.get("measurements.default_faldon_height", 0.05) or 0.05)


def _largo_tramo(t: dict) -> float:
    v = t.get("largo_m")
    v = v.get("valor") if isinstance(v, dict) else v
    try:
        return float(v) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def aplicar_borde(bd: dict, ambientes: list[dict], spa: dict) -> None:
    """El borde contestado (frentín / regrueso / faldón) → piezas del despiece + marcas del cálculo.

    Por cada ambiente que contestó, en SUS sectores: se sacan las piezas que había puesto el Paso 2 antes
    (`origen == paso2:borde`, así cambiar la respuesta no deja piezas viejas) y, si eligió regrueso o frentín/faldón,
    cada mesada recibe su pieza en `tramo["regrueso"]` / `tramo["frentin"]` con `ml` = el largo de la mesada (el frente)
    y el alto de la config (`alto_por_defecto`). «No lleva» no crea nada. Las marcas (`bd["regrueso"]`,
    `bd["regrueso_ml"]`, `bd["frentin"]`, `bd["frentin_ml"]`) salen de la suma de esas piezas, así el cálculo no cobra
    «1 ml por defecto». Qué opción activa qué marca sale de la config (`borde_efectos`). Si la mesada no tiene largo
    no se inventa nada (el pedido ya lo bloquea con `falta_medida_borde`). Modifica `bd` en el lugar."""
    marcas = set((contexto_por_ambiente_config().get("borde_efectos") or {}).values())
    if not marcas:
        return
    respondio = False
    activas: set[str] = set()
    sectores = {s.get("id"): s for s in ((bd.get("dual_read_result") or {}).get("sectores")) or [] if isinstance(s, dict)}
    for a in ambientes:
        borde = (spa.get(a["clave"]) or {}).get("borde")
        if _vacio(borde):
            continue
        respondio = True
        marca = efecto_borde(borde)
        for sid in a["sector_ids"]:
            sec = sectores.get(sid)
            if sec is None:
                continue
            sec["borde"] = borde
            for t in sec.get("tramos") or []:
                for m in marcas:
                    t[m] = [x for x in t.get(m) or [] if not (isinstance(x, dict) and x.get("origen") == ORIGEN_BORDE)]
                largo = _largo_tramo(t)
                if not marca or t.get("_derived") or largo <= 0 or pieza_sin_borde(t.get("descripcion")):
                    continue
                item = {"lado": "frente", "ml": round(largo, 2), "alto_m": round(_alto_borde(marca), 3), "alto_por_defecto": True,
                        "status": "CONFIRMADO", "origen": ORIGEN_BORDE, "opcion": str(borde)}
                if isinstance(t.get("quantity"), int) and t["quantity"] > 1:
                    item["quantity"] = t["quantity"]
                t.setdefault(marca, []).append(item)
                activas.add(marca)
    if not respondio:
        return
    previas = set(bd.get("borde_paso2_marcas") or [])
    for m in marcas:
        total = round(sum(float(x.get("ml") or 0) * int(x.get("quantity") or 1) for s_ in sectores.values()
                          for t in s_.get("tramos") or [] for x in t.get(m) or [] if isinstance(x, dict)), 2)
        if m in activas:
            bd[m] = True
            bd[f"{m}_ml"] = total
        elif m in previas:  # lo había puesto el Paso 2 y ya no: se apaga (lo que traía el pedido por otro lado se respeta)
            bd[m] = total > 0
            if total > 0:
                bd[f"{m}_ml"] = total
            else:
                bd.pop(f"{m}_ml", None)
        elif not bd.get(m):
            bd[m] = False
    bd["borde_paso2_marcas"] = sorted(activas)
