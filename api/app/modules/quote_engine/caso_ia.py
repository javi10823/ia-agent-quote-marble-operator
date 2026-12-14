"""Caso de la IA: arma, sin tocar la base ni el disco, el JSON `datos` de un presupuesto verificado.

Función pura: recibe el presupuesto (cualquier objeto con los atributos de `Quote`) y lo que el servicio
ya leyó (filas de `token_usage`, eventos de auditoría, hashes de los planos). El servicio
(`casos_ia.registrar_caso`) hace el I/O.

Forma de `datos` (versión de esquema 1; la usan el export anonimizado y las métricas):

    brief              str | None   primer mensaje del operador; si no, brief_original; si no, notas / web_input
    lectura_ia         dict | None  quote_breakdown.dual_read_ai_original (lo que leyó la IA, sin editar)
    despiece_confirmado dict | None quote_breakdown.verified_measurements
    despiece_final     dict | None  quote_breakdown.dual_read_result
    correcciones       list         quote_breakdown.correction_feedback
    precision          dict | None  quote_breakdown.despiece_accuracy
    calculo            {material, material_m2, mano_de_obra: [{descripcion, cantidad, total}], total_ars, total_usd}
    archivos           [{nombre, sha256, bytes, mime, ruta, drive_file_id, copiado}]
    modelos            {planos, agente}
    version_app        str | None   RAILWAY_GIT_COMMIT_SHA
    costo              {total_usd, llamadas, tokens_entrada, tokens_salida, por_origen: {origen: usd}}
    tiempos            {creado, contexto_confirmado, primer_pdf}   ISO 8601 o None
    alertas_vigia      dict | None  quotes.vigia
    cliente            {nombre, telefono, email, localidad, proyecto}   crudo: se anonimiza al exportar
    origen_pedido      str | None   quotes.source ("operator" o "web")
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable

VERSION_ESQUEMA = 1
ESTADO_VERIFICADO = "verificado"
ESTADO_PARCIAL = "parcial"


def _texto_de(contenido: Any) -> str:
    """El texto de un mensaje: string plano, o la lista de bloques del chat (se juntan los de tipo texto)."""
    if isinstance(contenido, str):
        return contenido.strip()
    if isinstance(contenido, list):
        partes = []
        for b in contenido:
            if isinstance(b, str):
                partes.append(b)
            elif isinstance(b, dict) and b.get("type") in (None, "text") and isinstance(b.get("text"), str):
                partes.append(b["text"])
        return "\n".join(p.strip() for p in partes if p.strip())
    return ""


def extraer_brief(quote: Any) -> str | None:
    """Lo que pidió el cliente/operador: 1.º mensaje del operador, o brief_original, o (pedidos web) notas/web_input."""
    for m in getattr(quote, "messages", None) or []:
        if isinstance(m, dict) and m.get("role") == "user":
            t = _texto_de(m.get("content"))
            if t:
                return t
    bd = getattr(quote, "quote_breakdown", None) or {}
    original = bd.get("brief_original")
    if isinstance(original, str) and original.strip():
        return original.strip()
    if isinstance(original, dict | list) and original:
        return json.dumps(original, ensure_ascii=False)
    notas = getattr(quote, "notes", None)
    if isinstance(notas, str) and notas.strip():
        return notas.strip()
    web = getattr(quote, "web_input", None)
    if web:
        return web.strip() if isinstance(web, str) else json.dumps(web, ensure_ascii=False, default=str)
    return None


def _resumen_calculo(quote: Any) -> dict:
    bd = getattr(quote, "quote_breakdown", None) or {}
    mo = []
    for it in bd.get("mo_items") or []:
        if isinstance(it, dict):
            mo.append({"descripcion": it.get("description"), "cantidad": it.get("quantity"), "total": it.get("total")})
    return {
        "material": bd.get("material_name") or getattr(quote, "material", None),
        "material_m2": bd.get("material_m2"),
        "mano_de_obra": mo,
        "total_ars": bd.get("total_ars") if bd.get("total_ars") is not None else getattr(quote, "total_ars", None),
        "total_usd": bd.get("total_usd") if bd.get("total_usd") is not None else getattr(quote, "total_usd", None),
    }


def construir_archivos(source_files: Iterable[Any] | None, hashes: dict[str, str | None] | None = None) -> list[dict]:
    """Un renglón por plano adjunto. `hashes` = {nombre: sha256} ya calculado por el servicio (None si no está en disco).

    `ruta` y `copiado` los completa el servicio después de copiar el archivo.
    """
    hashes = hashes or {}
    out = []
    for f in source_files or []:
        if not isinstance(f, dict) or not f.get("filename"):
            continue
        nombre = str(f["filename"])
        out.append({
            "nombre": nombre,
            "sha256": hashes.get(nombre),
            "bytes": f.get("size"),
            "mime": f.get("type"),
            "ruta": None,
            "drive_file_id": f.get("drive_file_id"),
            "copiado": False,
        })
    return out


def resumir_costo(usos: Iterable[Any] | None) -> dict:
    """Suma el costo de las llamadas a la IA del presupuesto. Cada uso: dict o fila con origen, cost_usd, input_tokens, output_tokens."""
    def g(u: Any, k: str, d: Any = 0) -> Any:
        return (u.get(k, d) if isinstance(u, dict) else getattr(u, k, d)) or d

    por_origen: dict[str, float] = {}
    total = 0.0
    n = ent = sal = 0
    for u in usos or []:
        c = float(g(u, "cost_usd", 0.0))
        o = g(u, "origen", None) or "agente"
        por_origen[o] = round(por_origen.get(o, 0.0) + c, 6)
        total += c
        n += 1
        ent += int(g(u, "input_tokens", 0))
        sal += int(g(u, "output_tokens", 0))
    return {"total_usd": round(total, 6), "llamadas": n, "tokens_entrada": ent, "tokens_salida": sal, "por_origen": por_origen}


def _iso(v: Any) -> str | None:
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v) if v else None


def resumir_tiempos(quote: Any, eventos: Iterable[Any] | None) -> dict:
    """creado = alta del presupuesto; contexto_confirmado = 1.º quote.context_confirmed; primer_pdf = 1.º docs.generated.

    Cada evento: dict o fila con event_type y created_at.
    """
    def primero(tipo: str) -> str | None:
        fechas = []
        for e in eventos or []:
            et = e.get("event_type") if isinstance(e, dict) else getattr(e, "event_type", None)
            ca = e.get("created_at") if isinstance(e, dict) else getattr(e, "created_at", None)
            if et == tipo and ca is not None:
                fechas.append(ca)
        if not fechas:
            return None
        try:
            return _iso(min(fechas))
        except TypeError:   # fechas con y sin zona horaria: se toma la primera cargada
            return _iso(fechas[0])

    creado = primero("quote.created") or _iso(getattr(quote, "created_at", None))
    return {
        "creado": creado,
        "contexto_confirmado": primero("quote.context_confirmed"),
        "primer_pdf": primero("docs.generated"),
    }


def estado_del_caso(lectura_ia: Any, despiece_final: Any) -> str:
    return ESTADO_VERIFICADO if lectura_ia and despiece_final else ESTADO_PARCIAL


def construir_datos(
    quote: Any,
    *,
    usos: Iterable[Any] | None = None,
    eventos: Iterable[Any] | None = None,
    hashes: dict[str, str | None] | None = None,
    modelos: dict[str, str] | None = None,
    version_app: str | None = None,
) -> dict:
    """Arma el dict `datos` del caso. No lee ni escribe nada fuera de sus argumentos."""
    bd = getattr(quote, "quote_breakdown", None) or {}
    return {
        "brief": extraer_brief(quote),
        "lectura_ia": bd.get("dual_read_ai_original") or None,
        "despiece_confirmado": bd.get("verified_measurements") or None,
        "despiece_final": bd.get("dual_read_result") or None,
        "correcciones": list(bd.get("correction_feedback") or []),
        "precision": bd.get("despiece_accuracy") or None,
        "calculo": _resumen_calculo(quote),
        "archivos": construir_archivos(getattr(quote, "source_files", None), hashes),
        "modelos": dict(modelos or {}),
        "version_app": version_app,
        "costo": resumir_costo(usos),
        "tiempos": resumir_tiempos(quote, eventos),
        "alertas_vigia": getattr(quote, "vigia", None) or None,
        "cliente": {
            "nombre": getattr(quote, "client_name", None),
            "telefono": getattr(quote, "client_phone", None),
            "email": getattr(quote, "client_email", None),
            "localidad": getattr(quote, "localidad", None),
            "proyecto": getattr(quote, "project", None),
        },
        "origen_pedido": getattr(quote, "source", None),
    }
