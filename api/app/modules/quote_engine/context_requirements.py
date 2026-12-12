"""Datos de contexto (Paso 2) que el presupuesto necesita para calcular.

Función pura: no toca la base ni llama a modelos. Dice qué falta ANTES de dejar pasar al despiece.
La lista de campos, cuáles bloquean y de dónde sale el valor por defecto del taller vive en la
config editable (`contexto.campos`); acá solo hay un respaldo con los mismos valores.

Reglas:
- obligatorio: sin el dato no se puede seguir (cliente, obra, material, localidad, anafe).
- con valor por defecto del taller: cuenta como completo, pero se informa en `por_defecto`
  para que la pantalla lo marque «regla del taller» y se pueda editar.
"""
from __future__ import annotations

from typing import Any

from app.core import company_config

_CAMPOS_RESPALDO: dict[str, dict] = {
    "client_name": {"etiqueta": "Cliente", "obligatorio": True},
    "project": {"etiqueta": "Obra", "obligatorio": True},
    "material": {"etiqueta": "Material", "obligatorio": True, "validar": "catalogo"},
    "localidad": {"etiqueta": "Localidad", "obligatorio": True, "validar": "zona_flete"},
    "anafe": {"etiqueta": "Anafe", "obligatorio": True},
    "colocacion": {"etiqueta": "Colocación", "obligatorio": False, "default_clave": "defaults.colocacion_particulares"},
    "plazo": {"etiqueta": "Plazo de entrega", "obligatorio": False, "default_clave": "delivery_days.display"},
    "forma_pago": {"etiqueta": "Forma de pago", "obligatorio": False, "default_clave": "defaults.forma_pago"},
    "tipo_obra": {"etiqueta": "Tipo de obra", "obligatorio": False, "default": "particular"},
}


def campos_config() -> dict[str, dict]:
    """Campos de contexto: de la config si está cargada, si no el respaldo."""
    cfg = company_config.get("contexto.campos", None)
    if isinstance(cfg, dict) and cfg:
        return {k: v for k, v in cfg.items() if isinstance(v, dict) and not k.startswith("_")}
    return _CAMPOS_RESPALDO


def _vacio(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in ("", "n/a", "na", "-", "null", "none"))


def contexto_desde_quote(quote: Any) -> dict:
    """Arma el contexto actual de un presupuesto (columnas + breakdown). `None` = dato desconocido.

    `anafe` y `colocacion`: la columna nace en False, así que no distingue «no» de «nadie lo contestó»:
    solo cuenta lo que quedó anotado en el breakdown, o la columna si dice que sí.
    """
    bd = getattr(quote, "quote_breakdown", None) or {}
    anafe = bd["anafe"] if "anafe" in bd else (True if getattr(quote, "anafe", None) else None)
    if anafe is None:
        sectores = ((bd.get("dual_read_result") or {}).get("sectores")) or []
        if sectores and not any(str(x.get("tipo") or "").lower() == "cocina" for x in sectores if isinstance(x, dict)):
            anafe = False  # sin cocina en este presupuesto no hay anafe que preguntar
    return {
        "client_name": getattr(quote, "client_name", None),
        "project": getattr(quote, "project", None),
        "material": getattr(quote, "material", None) or bd.get("material_name"),
        "localidad": getattr(quote, "localidad", None) or bd.get("localidad"),
        "anafe": anafe,
        "colocacion": bd["colocacion"] if "colocacion" in bd else (True if getattr(quote, "colocacion", None) else None),
        "plazo": bd.get("plazo") or bd.get("delivery_days"),
        "forma_pago": bd.get("forma_pago"),
        "tipo_obra": bd.get("tipo_obra"),
    }


def _default(campo: str, spec: dict) -> Any:
    clave = spec.get("default_clave")
    if clave:
        v = company_config.get(clave, None)
        if not _vacio(v):
            return v
    return spec.get("default")


def _material_valido(nombre: str) -> bool:
    from app.modules.quote_engine.calculator import _find_material

    try:
        return bool(_find_material(nombre).get("found"))
    except Exception:
        return False


def _zona_con_flete(localidad: str) -> bool:
    from app.modules.quote_engine.calculator import _find_flete

    try:
        return bool(_find_flete(localidad).get("found"))
    except Exception:
        return False


def faltantes(ctx: dict | None) -> dict:
    """{ok, faltantes:[{code, campo, etiqueta, mensaje}], por_defecto:[{campo, etiqueta, valor, origen}]}."""
    ctx = ctx if isinstance(ctx, dict) else {}
    falta: list[dict] = []
    defecto: list[dict] = []
    for campo, spec in campos_config().items():
        etiqueta = spec.get("etiqueta") or campo
        valor = ctx.get(campo)
        if _vacio(valor):
            if spec.get("obligatorio"):
                falta.append({"code": f"falta_{campo}", "campo": campo, "etiqueta": etiqueta,
                              "mensaje": f"Falta indicar: {etiqueta.lower()}"})
            else:
                d = _default(campo, spec)
                if not _vacio(d):
                    defecto.append({"campo": campo, "etiqueta": etiqueta, "valor": d, "origen": "regla del taller"})
            continue
        validar = spec.get("validar")
        if validar == "catalogo" and not _material_valido(str(valor)):
            falta.append({"code": "material_no_en_catalogo", "campo": campo, "etiqueta": etiqueta,
                          "mensaje": f"El material «{valor}» no está en el catálogo: elegí uno de la lista"})
        elif validar == "zona_flete" and not _zona_con_flete(str(valor)):
            falta.append({"code": "localidad_sin_flete", "campo": campo, "etiqueta": etiqueta,
                          "mensaje": f"La localidad «{valor}» no tiene flete cargado: elegí otra o pedí que se cargue"})
    return {"ok": not falta, "faltantes": falta, "por_defecto": defecto}
