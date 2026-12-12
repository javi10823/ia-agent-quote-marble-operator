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
    "pileta": {"etiqueta": "Pileta", "obligatorio": True},
    "zocalo": {"etiqueta": "Zócalo", "obligatorio": True},
    "colocacion": {"etiqueta": "Colocación", "obligatorio": False, "default_clave": "defaults.colocacion_particulares"},
    "plazo": {"etiqueta": "Plazo de entrega", "obligatorio": False, "default_clave": "delivery_days.display"},
    "forma_pago": {"etiqueta": "Forma de pago", "obligatorio": False, "default_clave": "defaults.forma_pago"},
    "tipo_obra": {"etiqueta": "Tipo de obra", "obligatorio": False, "default": "particular"},
}


def campos_config() -> dict[str, dict]:
    """Campos de contexto: de la config si está cargada, si no el respaldo."""
    cfg = company_config.get("contexto.campos", None)
    if isinstance(cfg, dict) and cfg:
        campos = {k: v for k, v in cfg.items() if isinstance(v, dict) and not k.startswith("_")}
        # Campos nuevos (pileta, zócalo) que la config guardada todavía no tiene: entran con el respaldo,
        # así no hace falta tocar la base. Si la config los define, manda la config.
        for k in ("pileta", "zocalo"):
            campos.setdefault(k, _CAMPOS_RESPALDO[k])
        return campos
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
        "pileta": bd.get("pileta") or getattr(quote, "pileta", None),
        "zocalo": bd.get("zocalo"),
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
        if validar == "catalogo":
            from app.modules.quote_engine.material_resolver import resolver_material

            r = resolver_material(str(valor))
            if r["confiable"]:
                continue
            if r["candidatos"]:
                falta.append({"code": "material_ambiguo", "campo": campo, "etiqueta": etiqueta,
                              "mensaje": f"No sé cuál es «{valor}»: elegí uno de los más parecidos",
                              "opciones": [c["nombre"] for c in r["candidatos"]]})
            elif not _material_valido(str(valor)):
                falta.append({"code": "material_no_en_catalogo", "campo": campo, "etiqueta": etiqueta,
                              "mensaje": f"El material «{valor}» no está en el catálogo: elegí uno de la lista"})
        if validar == "zona_flete" and not _zona_con_flete(str(valor)):
            falta.append({"code": "localidad_sin_flete", "campo": campo, "etiqueta": etiqueta,
                          "mensaje": f"La localidad «{valor}» no tiene flete cargado: elegí otra o pedí que se cargue"})
    return {"ok": not falta, "faltantes": falta, "por_defecto": defecto}


def pileta_a_codigo(valor: Any) -> tuple[str | None, str]:
    """Lo que el operador contesta de la pileta → (código del cálculo, texto para mostrar).

    «no lleva» → (None, «No lleva»). Apoyo → «apoyo». Empotrada, integrada o el modelo Johnson → pegado
    de pileta (`empotrada_cliente`, o `empotrada_johnson` si dice Johnson). Función pura.
    """
    t = str(valor or "").strip().lower()
    if not t or t in ("no lleva", "no", "sin pileta", "ninguna"):
        return None, "No lleva"
    if "apoy" in t:
        return "apoyo", "De apoyo"
    if "johnson" in t:
        return "empotrada_johnson", "Johnson"
    if "integr" in t:
        return "empotrada_cliente", "Integrada"
    return "empotrada_cliente", "Empotrada"


def zocalo_lleva(valor: Any) -> tuple[bool, float | None]:
    """«Sí, 5 cm» → (True, 0.05). «No lleva» → (False, None). Sin alto → None (se usa el de la config)."""
    import re

    t = str(valor or "").strip().lower()
    if not t or t.startswith("no") or "no lleva" in t or t in ("sin zocalo", "sin zócalo"):
        return False, None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*cm", t)
    return True, (float(m.group(1).replace(",", ".")) / 100 if m else None)


def aplicar_zocalo_trasero(bd: dict, alto_m: float | None) -> None:
    """Agrega el zócalo trasero (largo de la mesada × alto) a cada mesada de la tarjeta que no tenga uno.

    Las islas y las patas no llevan zócalo. Si el brief ya trajo zócalos en ese tramo, no se toca.
    El alto sin dato sale de `measurements.default_zocalo_height`. Modifica `bd` en el lugar.
    """
    alto = alto_m or float(company_config.get("measurements.default_zocalo_height", 0.05) or 0.05)
    for sector in ((bd.get("dual_read_result") or {}).get("sectores")) or []:
        agregado = 0.0
        for tramo in sector.get("tramos") or []:
            desc = str(tramo.get("descripcion") or "").lower()
            if tramo.get("zocalos") or "isla" in desc or "pata" in desc:
                continue
            largo = (tramo.get("largo_m") or {}).get("valor")
            if not largo:
                continue
            qty = int(tramo.get("quantity") or 1)
            tramo["zocalos"] = [{
                "tipo": "zocalo", "lado": "trasero", "ml": round(float(largo), 2), "alto_m": round(alto, 3),
                "m2": round(float(largo) * alto * qty, 2), "quantity": qty, "status": "CONFIRMADO",
                "opus_ml": None, "sonnet_ml": None,
            }]
            agregado += float(largo) * alto * qty
        tot = sector.get("m2_total")
        if agregado and isinstance(tot, dict) and isinstance(tot.get("valor"), (int, float)):
            tot["valor"] = round(tot["valor"] + agregado, 2)
