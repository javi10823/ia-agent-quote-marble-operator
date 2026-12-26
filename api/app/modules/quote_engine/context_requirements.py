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

import json
from pathlib import Path
from typing import Any

from app.core import company_config
from app.modules.quote_engine.pileta_tipo import codigo_integrada, es_integrada, etiqueta_integrada

# Una sola copia de «lo de siempre»: el archivo `catalog/config.json` (campos, ambientes e isla). Si la base no
# los trae o los trae a medias, se completa con esto.
_ARCHIVO = json.loads((Path(__file__).resolve().parents[3] / "catalog" / "config.json").read_text(encoding="utf-8"))
_CAMPOS_RESPALDO: dict[str, dict] = {k: v for k, v in _ARCHIVO["contexto"]["campos"].items() if isinstance(v, dict)}


def campos_config() -> dict[str, dict]:
    """Campos de contexto: de la config si está cargada, si no el respaldo."""
    cfg = company_config.get("contexto.campos", None)
    if isinstance(cfg, dict) and cfg:
        campos = {k: v for k, v in cfg.items() if isinstance(v, dict) and not k.startswith("_")}
        # Campos nuevos (pileta, zócalo) que la config guardada todavía no tiene: entran con el respaldo,
        # así no hace falta tocar la base. Si la config los define, manda la config.
        for k in ("pileta", "zocalo"):
            campos[k] = {**_CAMPOS_RESPALDO[k], **campos.get(k, {})}   # si la base solo trae «obligatorio», no pierde la etiqueta
        return campos
    return _CAMPOS_RESPALDO


# ── Ambientes: cada ambiente (cocina, baño, lavadero…) lleva su propia pileta, zócalo y anafe ──
_AMBIENTES_RESPALDO: dict[str, dict] = dict(_ARCHIVO["contexto"]["ambientes"])
_AMBIENTES_EXTRA_RESPALDO: dict[str, dict] = dict(_ARCHIVO["ambientes_extra"])
_CONTEXTO_POR_AMBIENTE_RESPALDO: dict = dict(_ARCHIVO["contexto_por_ambiente"])


def ambientes_config() -> dict[str, dict]:
    """Ambientes de la config editable (`contexto.ambientes`); si no está cargada, el respaldo."""
    cfg = company_config.get("contexto.ambientes", None)
    base = {k: {**_AMBIENTES_RESPALDO.get(k, {}), **v} for k, v in cfg.items() if isinstance(v, dict)} \
        if isinstance(cfg, dict) and cfg else dict(_AMBIENTES_RESPALDO)   # lo que falte de un ambiente (etiqueta, servicios) sale del respaldo
    # Ambientes que van aparte de su ambiente de siempre (la isla tiene su propia pileta y anafe, no son los de la
    # cocina). Es una clave de la raíz de la config para que llegue sola a la base ya cargada; van primero.
    extra = company_config.get("ambientes_extra", None)
    if not isinstance(extra, dict):
        extra = _AMBIENTES_EXTRA_RESPALDO
    extras = {k: {**_AMBIENTES_EXTRA_RESPALDO.get(k, {}), **v} for k, v in extra.items() if isinstance(v, dict)}
    quitar = {_sin_acentos(str(s)) for v in extras.values() for s in v.get("sinonimos") or []}
    for k, v in base.items():  # «isla» ya no cuenta como sinónimo de la cocina
        if k not in extras and v.get("sinonimos"):
            base[k] = {**v, "sinonimos": [s for s in v["sinonimos"] if _sin_acentos(str(s)) not in quitar]}
    return {**extras, **{k: v for k, v in base.items() if k not in extras}}


def por_ambiente_desde() -> int:
    try:
        return max(2, int(company_config.get("contexto.por_ambiente_desde", 2) or 2))
    except (TypeError, ValueError):
        return 2


def zocalo_excluye_piezas() -> list[str]:
    v = company_config.get("contexto.zocalo_excluye_piezas", None)
    return [str(x).lower() for x in v] if isinstance(v, list) and v else ["isla", "pata"]


def borde_excluye_piezas() -> list[str]:
    """Palabras de las piezas que no llevan borde (pata de isla: `contexto.borde_excluye_piezas`)."""
    v = company_config.get("contexto.borde_excluye_piezas", None)
    return [str(x).lower() for x in v] if isinstance(v, list) and v else ["pata", "patas"]


def pieza_sin_borde(descripcion: Any) -> bool:
    d = str(descripcion or "").lower()
    return any(x in d for x in borde_excluye_piezas())


def _sin_acentos(t: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def normalizar_ambiente(texto: Any) -> str:
    """Lo que dice el brief («cocina», «vanitory», «baño») → clave del ambiente de la config; `_otro` si no calza."""
    t = _sin_acentos(str(texto or ""))
    if not t.strip():
        return "cocina"
    for clave, spec in ambientes_config().items():
        for sin in spec.get("sinonimos") or []:
            if _sin_acentos(str(sin)) in t:
                return clave
    return "_otro"


def ambientes_en_linea(texto: Any) -> list[tuple[str, str]]:
    """Ambientes que nombra un renglón, en el orden en que aparecen: [(clave, palabra como la escribió el brief)].

    Los sinónimos salen de la config (`contexto.ambientes` + `ambientes_extra`); no hay palabras fijas en el código."""
    import re

    original = str(texto or "")
    t = _sin_acentos(original)  # la normalización no cambia el largo: las posiciones valen para el original
    hallados: list[tuple[int, str, str]] = []
    for clave, spec in ambientes_config().items():
        mejor = None
        for sin in spec.get("sinonimos") or []:
            m = re.search(rf"(?<![a-z0-9]){re.escape(_sin_acentos(str(sin)))}", t)
            if m and (mejor is None or m.start() < mejor[0]):
                mejor = (m.start(), original[m.start():m.end()])
        if mejor:
            hallados.append((mejor[0], clave, mejor[1]))
    hallados.sort()
    return [(c, p) for _pos, c, p in hallados]


def ambiente_extra_en(texto: Any) -> str | None:
    """Clave del ambiente «aparte» (`ambientes_extra`: la isla) que nombra el texto, o None. La config manda."""
    extra = company_config.get("ambientes_extra", None)
    claves = set(extra if isinstance(extra, dict) else _AMBIENTES_EXTRA_RESPALDO)
    return next((c for c, _p in ambientes_en_linea(texto) if c in claves), None)


def ambiente_de_cabecera(linea: str, usadas: dict[str, int]) -> dict | None:
    """Ambiente que encabeza un renglón (el primero que nombra), con clave única dentro del pedido.

    `usadas` cuenta cuántas veces se usó cada clave base: el segundo baño es «bano-2» / «Baño 2». Se modifica.
    None si el renglón no nombra ningún ambiente."""
    hall = ambientes_en_linea(linea)
    if not hall:
        return None
    base, palabra = hall[0]
    spec = ambientes_config().get(base) or {}
    n = usadas.get(base, 0) + 1
    usadas[base] = n
    etiqueta = spec.get("etiqueta") or base.title()
    return {"clave": base if n == 1 else f"{base}-{n}", "base": base,
            "etiqueta": etiqueta if n == 1 else f"{etiqueta} {n}", "pieza": palabra.strip().capitalize()}


def contexto_por_ambiente_config() -> dict:
    """Config del Paso 2 por ambiente (`contexto_por_ambiente`): llega sola a la base ya cargada, como `ambientes_extra`.

    Si la base trae solo una parte, lo que falta sale del archivo de config."""
    cfg = company_config.get("contexto_por_ambiente", None)
    base = dict(_CONTEXTO_POR_AMBIENTE_RESPALDO)
    if isinstance(cfg, dict):
        base.update({k: v for k, v in cfg.items() if not k.startswith("_")})
    return base


def vista_por_ambientes_activa() -> bool:
    return bool(contexto_por_ambiente_config().get("vista_por_ambientes"))


def numeros_opciones() -> dict[str, int]:
    """«dos»→2, «3»→3…: cuántas opciones pide «dos opciones de mármol» (config)."""
    raw = contexto_por_ambiente_config().get("numeros_opciones")
    out: dict[str, int] = {}
    for k, v in (raw.items() if isinstance(raw, dict) else []):
        try:
            if int(v) >= 2:
                out[str(k).lower()] = int(v)
        except (TypeError, ValueError):
            continue
    return out


def obra_por_defecto(cliente: Any, localidad: Any) -> str | None:
    """Obra cuando el brief no trae «Obra:»: la plantilla de la config («{cliente} - {localidad}»).

    None si falta el cliente o la localidad. Nunca el nombre de una sección ni el chip «Ambiente» del Paso 1."""
    c = "" if _vacio(cliente) else str(cliente).strip()
    l = "" if _vacio(localidad) else str(localidad).strip()
    plantilla = str(contexto_por_ambiente_config().get("obra_por_defecto") or "")
    if not plantilla or not c or not l:
        return None
    return plantilla.replace("{cliente}", c).replace("{localidad}", l)[:450]


def ambientes_del_quote(bd: dict | None) -> list[dict]:
    """Ambientes con mesadas del presupuesto: [{clave, etiqueta, servicios, sector_id, piezas}], en orden.

    Un sector sin tramos pero con piezas que todavía no tienen medida (`piezas_sin_medida`: el vanitory que el
    brief nombra sin medirlo) también es un ambiente: tiene que preguntar su pileta y su zócalo."""
    cfg = ambientes_config()
    out: list[dict] = []
    for sec in (((bd or {}).get("dual_read_result") or {}).get("sectores")) or []:
        if not isinstance(sec, dict) or not ((sec.get("tramos") or []) or (sec.get("piezas_sin_medida") or [])):
            continue
        clave = normalizar_ambiente(sec.get("tipo"))
        spec = cfg.get(clave) or cfg.get("_otro") or {}
        existente = next((a for a in out if a["clave"] == clave), None)
        piezas = [str(t.get("descripcion") or "") for t in sec.get("tramos") or []] + \
            [str(x) for x in sec.get("piezas_sin_medida") or []]
        if existente:
            existente["piezas"].extend(piezas)
            existente["sector_ids"].append(sec.get("id"))
            continue
        out.append({"clave": clave, "etiqueta": sec.get("etiqueta") or spec.get("etiqueta") or clave.title(),
                    "servicios": list(spec.get("servicios") or ["pileta", "zocalo"]),
                    "sector_ids": [sec.get("id")], "piezas": piezas})
    return out


def modo_por_ambiente(ambientes: list[dict] | None) -> bool:
    return bool(ambientes) and len(ambientes) >= por_ambiente_desde()


def anafe_por_ambiente(ambientes: list[dict] | None) -> bool:
    """El anafe se pregunta por ambiente solo si hay 2 o más ambientes que pueden llevarlo."""
    return modo_por_ambiente(ambientes) and sum(1 for a in ambientes or [] if "anafe" in a["servicios"]) >= 2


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
    ambientes = ambientes_del_quote(bd)
    return {
        "_ambientes": ambientes,
        "servicios_por_ambiente": bd.get("servicios_por_ambiente") or {},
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


def _parece_lista_o_descripcion(texto: str) -> bool:
    """«cuarzo blanco con brillitos, travertino»: varias cosas juntas o una descripción, no UN material.
    El catálogo lo «encontraba» por una palabra suelta y el cálculo salía con el material equivocado."""
    import re

    t = f" {texto.strip().lower()} "
    return "," in t or bool(re.search(r"\s(o|y|con|tipo|como)\s", t)) and len(t.split()) >= 5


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
    ambientes = ctx.get("_ambientes") or []
    por_amb = modo_por_ambiente(ambientes)
    anafe_amb = anafe_por_ambiente(ambientes)
    spa = ctx.get("servicios_por_ambiente") if isinstance(ctx.get("servicios_por_ambiente"), dict) else {}
    if por_amb:
        # Pileta, zócalo (y anafe si hay 2+ ambientes que lo llevan): una respuesta por ambiente.
        etiquetas = {"pileta": "Pileta", "zocalo": "Zócalo", "anafe": "Anafe"}
        for a in ambientes:
            for srv in a["servicios"]:
                if srv == "anafe" and not anafe_amb:
                    continue
                if _vacio((spa.get(a["clave"]) or {}).get(srv)):
                    falta.append({"code": f"falta_{srv}", "campo": srv, "etiqueta": f"{etiquetas[srv]} · {a['etiqueta']}",
                                  "ambiente": a["clave"],
                                  "mensaje": f"Falta indicar: {etiquetas[srv].lower()} de {a['etiqueta'].lower()}"})
    for campo, spec in campos_config().items():
        if por_amb and (campo in ("pileta", "zocalo") or (campo == "anafe" and anafe_amb)):
            continue  # ya se preguntó por ambiente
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
            elif _parece_lista_o_descripcion(str(valor)) or not _material_valido(str(valor)):
                falta.append({"code": "material_no_en_catalogo", "campo": campo, "etiqueta": etiqueta,
                              "mensaje": f"El material «{valor}» no está en el catálogo: elegí uno de la lista"})
        if validar == "zona_flete" and not _zona_con_flete(str(valor)):
            falta.append({"code": "localidad_sin_flete", "campo": campo, "etiqueta": etiqueta,
                          "mensaje": f"La localidad «{valor}» no tiene flete cargado: elegí otra o pedí que se cargue"})
    return {"ok": not falta, "faltantes": falta, "por_defecto": defecto}


def pileta_a_codigo(valor: Any) -> tuple[str | None, str]:
    """Lo que el operador contesta de la pileta → (código del cálculo, texto para mostrar).

    «no lleva» → (None, «No lleva»). Apoyo → «apoyo». Empotrada o el modelo Johnson → pegado de pileta
    (`empotrada_cliente`, o `empotrada_johnson` si dice Johnson). Integrada → «integrada» o «integrada_<variante>».
    Función pura.
    """
    t = str(valor or "").strip().lower()
    if not t or t in ("no lleva", "no", "sin pileta", "ninguna"):
        return None, "No lleva"
    if "apoy" in t:
        return "apoyo", "De apoyo"
    if "johnson" in t:
        return "empotrada_johnson", "Johnson"
    if es_integrada(t):
        return codigo_integrada(t), etiqueta_integrada(t)
    return "empotrada_cliente", "Empotrada"


def zocalo_lleva(valor: Any) -> tuple[bool, float | None]:
    """«Sí, 5 cm» → (True, 0.05). «No lleva» → (False, None). Sin alto → None (se usa el de la config)."""
    import re

    t = str(valor or "").strip().lower()
    if not t or t.startswith("no") or "no lleva" in t or t in ("sin zocalo", "sin zócalo"):
        return False, None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*cm", t)
    return True, (float(m.group(1).replace(",", ".")) / 100 if m else None)


ORIGEN_ZOCALO_PASO2 = "paso2:zocalo"


def quitar_zocalo_trasero(bd: dict, sector_ids: list | None = None) -> None:
    """Saca los zócalos que puso el Paso 2 (`origen == paso2:zocalo`) y devuelve sus m² al total del sector.

    Sirve para que cambiar la respuesta («Sí, 5 cm» → «Sí, 7 cm» o «No lleva») no deje el zócalo viejo. Los zócalos
    que trajo el brief o el operador (sin ese origen) no se tocan. Modifica `bd` en el lugar."""
    for sector in ((bd.get("dual_read_result") or {}).get("sectores")) or []:
        if sector_ids is not None and sector.get("id") not in sector_ids:
            continue
        sacado = 0.0
        for tramo in sector.get("tramos") or []:
            propios = [z for z in tramo.get("zocalos") or [] if isinstance(z, dict) and z.get("origen") == ORIGEN_ZOCALO_PASO2]
            if not propios:
                continue
            sacado += sum(float(z.get("m2") or 0) for z in propios)
            tramo["zocalos"] = [z for z in tramo["zocalos"] if z not in propios]
        tot = sector.get("m2_total")
        if sacado and isinstance(tot, dict) and isinstance(tot.get("valor"), (int, float)):
            tot["valor"] = round(tot["valor"] - sacado, 2)


def aplicar_zocalo_trasero(bd: dict, alto_m: float | None, sector_ids: list | None = None) -> None:
    """Agrega el zócalo trasero (largo de la mesada × alto) a cada mesada de la tarjeta que no tenga uno.

    Las piezas que no llevan zócalo (isla, pata: `contexto.zocalo_excluye_piezas`) se saltean. Si el brief ya
    trajo zócalos en ese tramo, no se toca. Con `sector_ids` solo se aplica en esos sectores (un ambiente).
    El alto sin dato sale de `measurements.default_zocalo_height`. Modifica `bd` en el lugar.
    """
    alto = alto_m or float(company_config.get("measurements.default_zocalo_height", 0.05) or 0.05)
    excluye = zocalo_excluye_piezas()
    for sector in ((bd.get("dual_read_result") or {}).get("sectores")) or []:
        if sector_ids is not None and sector.get("id") not in sector_ids:
            continue
        if sector.get("zocalos_del_plano"):  # ya están los que pide el plano, ni uno más
            continue
        agregado = 0.0
        for tramo in sector.get("tramos") or []:
            desc = str(tramo.get("descripcion") or "").lower()
            if tramo.get("zocalos") or any(x in desc for x in excluye):
                continue
            largo = (tramo.get("largo_m") or {}).get("valor")
            if not largo:
                continue
            qty = int(tramo.get("quantity") or 1)
            tramo["zocalos"] = [{
                "tipo": "zocalo", "lado": "trasero", "ml": round(float(largo), 2), "alto_m": round(alto, 3),
                "m2": round(float(largo) * alto * qty, 2), "quantity": qty, "status": "CONFIRMADO",
                "opus_ml": None, "sonnet_ml": None, "origen": ORIGEN_ZOCALO_PASO2,
            }]
            agregado += float(largo) * alto * qty
        tot = sector.get("m2_total")
        if agregado and isinstance(tot, dict) and isinstance(tot.get("valor"), (int, float)):
            tot["valor"] = round(tot["valor"] + agregado, 2)


def ajustar_zocalos_del_plano(bd: dict, lleva: bool, alto_m: float | None, sector_ids: list) -> None:
    """La respuesta del operador manda sobre los zócalos verificados del plano: «No lleva» los saca (se guardan por si
    vuelve a «Sí») y otro alto los cambia. Los que editó a mano no se tocan."""
    for sector in ((bd.get("dual_read_result") or {}).get("sectores")) or []:
        if sector.get("id") not in sector_ids or not sector.get("zocalos_del_plano"):
            continue
        for tramo in sector.get("tramos") or []:
            guardados = tramo.pop("zocalos_guardados", [])
            todos = list(tramo.get("zocalos") or []) + guardados
            propios = [z for z in todos if not z.get("_manual") and z.get("tipo") != "alzada"]
            resto = [z for z in todos if z not in propios]
            if not lleva:
                tramo["zocalos"] = resto
                if propios:
                    tramo["zocalos_guardados"] = propios
                continue
            for z in propios:
                if alto_m and z.get("alto_m") != round(alto_m, 3):
                    z["alto_m"] = round(alto_m, 3)
                    z["m2"] = round(float(z.get("ml") or 0) * alto_m * int(z.get("quantity") or 1), 2)
            tramo["zocalos"] = resto + propios


def servicios_del_quote(spa: dict | None, bd: dict | None) -> dict:
    """Deja solo las respuestas de los ambientes que ESTE presupuesto tiene.

    El Paso 2 se contesta una vez por pedido, pero cada presupuesto (uno por material) puede traer solo
    una parte de los ambientes: el de solo vanitory no paga el anafe ni la pileta de la cocina.
    Si el presupuesto no tiene ambientes identificables, no se filtra nada."""
    claves = {a["clave"] for a in ambientes_del_quote(bd)}
    if not claves or not isinstance(spa, dict):
        return dict(spa or {})
    reps = repeticiones_por_ambiente(bd)
    out: dict = {}
    for k, v in spa.items():
        clave = normalizar_ambiente(k)
        if clave not in claves:
            continue
        # «Mesada × 12»: una pileta y un anafe por cada unidad repetida (decisión de Javi).
        out[k] = {**v, "repeticiones": reps[clave]} if isinstance(v, dict) and reps.get(clave, 1) > 1 else v
    return out


def repeticiones_por_ambiente(bd: dict | None) -> dict[str, int]:
    """Cuántas veces se repite cada ambiente («× N»): la mayor `quantity` de sus tramos (1 si no declara ninguna).

    Es el máximo y no la suma: un ambiente en L con dos tramos de ×1 sigue llevando UNA pileta."""
    out: dict[str, int] = {}
    for sec in (((bd or {}).get("dual_read_result") or {}).get("sectores")) or []:
        if not isinstance(sec, dict):
            continue
        clave = normalizar_ambiente(sec.get("tipo"))
        for t in sec.get("tramos") or []:
            try:
                q = int((t or {}).get("quantity") or 1)
            except (TypeError, ValueError):
                q = 1
            out[clave] = max(out.get(clave, 1), q, 1)
    return out


def aplicar_servicios_a_inputs(inputs: dict, agg: dict, spa: dict) -> None:
    """Vuelca el agregado del Paso 2 en los inputs del cálculo. Nunca baja una cantidad mayor que ya traiga el modelo.

    Con piletas integradas la cantidad es la contestada, exacta: el modelo cuenta todas las piletas juntas y las
    integradas van en su propio renglón (se cobrarían dos veces)."""
    if agg["hay_respuesta"]:
        agg = _conservar_variantes(agg, inputs)
        exacta = agg.get("exacta") or not agg["pileta"] or es_integrada(agg["pileta"]) or bool(agg.get("pileta_integradas"))
        inputs["pileta"] = agg["pileta"]
        inputs["pileta_qty"] = agg["pileta_qty"] if exacta else max(agg["pileta_qty"], _entero(inputs.get("pileta_qty")))
        inputs.pop("pileta_integradas", None)
        if agg.get("pileta_integradas"):
            inputs["pileta_integradas"] = dict(agg["pileta_integradas"])
        inputs["pileta_apoyo_extra"] = agg["pileta_apoyo_extra"]
        if agg.get("pileta_sku") and not inputs.get("pileta_modelos"):
            inputs["pileta_sku"] = agg["pileta_sku"]
        if agg["pileta"] is None:
            inputs.pop("pileta_sku", None)
            inputs.pop("pileta_modelos", None)
    if [r.get("anafe") for r in (spa or {}).values() if isinstance(r, dict) and r.get("anafe") is not None]:
        inputs["anafe"] = agg["anafe"]
        if agg["anafe"]:
            inputs["anafe_qty"] = max(agg["anafe_qty"], _entero(inputs.get("anafe_qty")))


def _conservar_variantes(agg: dict, inputs: dict) -> dict:
    """«Integrada» sin variante en el Paso 2 no pisa la variante que los inputs ya nombran (la eligió el operador en las
    opciones o en el chat): cambia el precio. La que el Paso 2 sí nombra manda. Solo decide el tipo, no la cantidad."""
    contestadas = dict(agg.get("pileta_integradas") or {})
    en_principal = es_integrada(agg["pileta"])
    if en_principal:
        contestadas = {agg["pileta"]: agg["pileta_qty"], **contestadas}
    if "integrada" not in contestadas:
        return agg
    elegidas: dict[str, int] = {}
    principal = {inputs.get("pileta"): inputs.get("pileta_qty") or 1} if es_integrada(inputs.get("pileta")) else {}
    for k, n in [*principal.items(), *(inputs.get("pileta_integradas") or {}).items()]:
        cod = codigo_integrada(k)
        if cod != "integrada":
            elegidas[cod] = elegidas.get(cod, 0) + _entero(n)
    libres = [(c, n - contestadas.get(c, 0)) for c, n in elegidas.items() if n > contestadas.get(c, 0)]
    if not libres:
        return agg
    resueltas: dict[str, int] = {}
    for cod, n in contestadas.items():
        if cod != "integrada":
            resueltas[cod] = resueltas.get(cod, 0) + n
            continue
        for i, (libre, cuantas) in enumerate(libres):
            toma = n if i == len(libres) - 1 else min(n, cuantas)
            if toma:
                resueltas[libre] = resueltas.get(libre, 0) + toma
            n -= toma
    out = {**agg, "pileta_integradas": resueltas}
    if en_principal:
        out["pileta"] = next(iter(resueltas))
        out["pileta_qty"] = resueltas.pop(out["pileta"])
    return out


def _respuestas_pileta(spa: dict | None, bd: dict | None) -> dict:
    """Lo contestado de pileta en los ambientes de este presupuesto: {ambiente: [respuesta, cantidad, repeticiones]}."""
    return {k: [str(r["pileta"]), _entero(r.get("pileta_qty")) or 1, _entero(r.get("repeticiones")) or 1]
            for k, r in servicios_del_quote(spa, bd).items() if isinstance(r, dict) and not _vacio(r.get("pileta"))}


def guardar_pileta_de_opciones(bd: dict, data: dict) -> None:
    """El operador cambió la pileta en Opciones, después del Paso 2: esa elección manda para ESTE presupuesto.

    Es del presupuesto entero, así que no se toca lo contestado en cada ambiente: queda aparte y vale mientras esas
    respuestas no cambien. La variante de la integrada no se anota (la lleva el cálculo y el chat la puede cambiar)."""
    bd.pop("pileta_opciones", None)
    respuestas = _respuestas_pileta(bd.get("servicios_por_ambiente"), bd)
    if not respuestas:
        return
    tipo = data.get("pileta") or None
    n_integradas = sum(_entero(n) for n in (data.get("pileta_integradas") or {}).values())
    bd["pileta_opciones"] = {
        "respuestas": respuestas, "pileta": "integrada" if es_integrada(tipo) else tipo,
        "pileta_qty": (_entero(data.get("pileta_qty")) or 1) if tipo else 0,
        "pileta_apoyo_extra": _entero(data.get("pileta_apoyo_extra")), "pileta_sku": data.get("pileta_sku"),
        "pileta_integradas": {"integrada": n_integradas} if n_integradas else {},
    }


def servicios_confirmados(bd: dict | None, spa: dict | None = None) -> dict:
    """Lo último que confirmó el operador: el Paso 2 o, si después cambió la pileta en Opciones, esa pileta."""
    bd = bd or {}
    spa = bd.get("servicios_por_ambiente") if spa is None else spa
    agg = servicios_para_calculo(servicios_del_quote(spa, bd))
    op = bd.get("pileta_opciones")
    if isinstance(op, dict) and op.get("respuestas") == _respuestas_pileta(spa, bd):
        agg.pop("pileta_integradas", None)
        agg.update({k: op.get(k) for k in ("pileta", "pileta_qty", "pileta_apoyo_extra")}, hay_respuesta=True, de_opciones=True)
        for k in ("pileta_integradas", "pileta_sku"):
            if op.get(k):
                agg[k] = op[k]
    return agg


def pileta_reconfirmada(bd: dict, contestada: Any) -> Any:
    """Paso 2 de un solo ambiente confirmado de nuevo: si la pileta es la que ya estaba contestada, sigue valiendo lo que
    el operador eligió después (Opciones o chat). Si cambió, manda la nueva. Modifica `bd`."""
    respuestas = list(_respuestas_pileta(bd.get("servicios_por_ambiente"), bd).values())
    if len(respuestas) != 1 or pileta_a_codigo(respuestas[0][0]) != pileta_a_codigo(contestada):
        olvidar_variante(bd)
        return contestada
    return _conservar_variantes(servicios_confirmados(bd), bd)["pileta"]


def olvidar_variante(bd: dict) -> None:
    """El operador cambió la pileta en el Paso 2: lo elegido antes en Opciones o en el chat ya no cuenta."""
    bd.pop("pileta_opciones", None)
    if es_integrada(bd.get("pileta")):
        bd["pileta"] = "integrada"
    if bd.pop("pileta_integradas", None):
        extras = servicios_para_calculo(servicios_del_quote(bd.get("servicios_por_ambiente"), bd)).get("pileta_integradas")
        if extras:
            bd["pileta_integradas"] = extras


def _entero(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def servicios_para_calculo(spa: dict | None, ambientes: list[dict] | None = None) -> dict:
    """Lo que contestó el operador por ambiente → lo que lee el cálculo. Función pura.

    - pileta con pegado (Empotrada/Johnson): `pileta` + `pileta_qty` (suma de cantidades).
    - de apoyo: si hay alguna con pegado van como `pileta_apoyo_extra`; si no, `pileta="apoyo"` con su cantidad.
    - integradas: si no hay de otro tipo van en `pileta`; si no, aparte en `pileta_integradas` {código: cantidad}.
    - todo «No lleva» → sin pileta.  `anafe` = algún ambiente dice sí; `anafe_qty` = cuántos.
    """
    pegado = 0
    apoyo = 0
    integradas: dict[str, int] = {}
    johnson = False
    anafes = 0
    hay_respuesta = False
    for clave, r in (spa or {}).items():
        if not isinstance(r, dict):
            continue
        if not _vacio(r.get("pileta")):
            hay_respuesta = True
            cod, _ = pileta_a_codigo(r.get("pileta"))
            try:
                n = max(1, min(int(r.get("pileta_qty") or 1), int(company_config.get("contexto.pileta_qty_max", 4) or 4)))
            except (TypeError, ValueError):
                n = 1
            n *= _entero(r.get("repeticiones")) or 1
            if cod == "apoyo":
                apoyo += n
            elif es_integrada(cod):
                integradas[cod] = integradas.get(cod, 0) + n
            elif cod:
                pegado += n
                johnson = johnson or cod == "empotrada_johnson"
        if r.get("anafe") is True or str(r.get("anafe")).lower() in ("sí", "si", "true", "1"):
            anafes += _entero(r.get("repeticiones")) or 1
    out: dict = {"hay_respuesta": hay_respuesta, "anafe": anafes > 0, "anafe_qty": anafes}
    if pegado:
        out.update(pileta="empotrada_johnson" if johnson and pegado == 1 and not apoyo else "empotrada_cliente",
                   pileta_qty=pegado, pileta_apoyo_extra=apoyo)
    elif apoyo:
        out.update(pileta="apoyo", pileta_qty=apoyo, pileta_apoyo_extra=0)
    elif integradas:
        cod = next(iter(integradas))
        out.update(pileta=cod, pileta_qty=integradas.pop(cod), pileta_apoyo_extra=0)
    else:
        out.update(pileta=None, pileta_qty=0, pileta_apoyo_extra=0)
    if integradas:
        out["pileta_integradas"] = integradas
    return out


def aplicar_servicios_por_ambiente(bd: dict, cols: dict, spa: dict, ambientes: list[dict], anafe_por_amb: bool = False) -> None:
    """Guarda lo contestado por ambiente y deja el agregado en las claves que lee el cálculo.

    `bd["servicios_por_ambiente"]` = lo contestado; `bd["pileta"]`/`cols["pileta"]`/`bd["pileta_qty_cero"]` =
    el agregado (para el PDF y el chip de piletas); el zócalo trasero se agrega solo en los ambientes que
    dicen «Sí». Modifica `bd` y `cols` en el lugar.
    """
    cambio = _respuestas_pileta(bd.get("servicios_por_ambiente"), bd) != _respuestas_pileta(spa, bd)
    bd["servicios_por_ambiente"] = {k: dict(v) for k, v in spa.items()}
    if cambio:
        olvidar_variante(bd)
    agg = servicios_confirmados(bd) if bd.get("pileta_opciones") else servicios_para_calculo(spa, ambientes)
    agg = _conservar_variantes(agg, bd)  # confirmar de nuevo sin tocar la pileta no cambia la variante elegida
    if agg["hay_respuesta"]:
        cols["pileta"] = agg["pileta"]
        bd["pileta"] = pileta_a_codigo(agg["pileta"])[1]
        bd["pileta_qty_cero"] = agg["pileta"] is None
    if anafe_por_amb:
        cols["anafe"] = agg["anafe"]
        bd["anafe"] = agg["anafe"]
    textos = []
    for a in ambientes:
        r = spa.get(a["clave"]) or {}
        if _vacio(r.get("zocalo")):
            continue
        lleva, alto = zocalo_lleva(r["zocalo"])
        textos.append(f"{a['etiqueta']}: " + ("Sí" + (f", {round(alto * 100)} cm" if alto else "") if lleva else "No lleva"))
        quitar_zocalo_trasero(bd, sector_ids=a["sector_ids"])  # cambiar la respuesta no deja el zócalo viejo
        ajustar_zocalos_del_plano(bd, lleva, alto, a["sector_ids"])
        if lleva:
            aplicar_zocalo_trasero(bd, alto, sector_ids=a["sector_ids"])
    if textos:
        bd["zocalo"] = " · ".join(textos)


def bloque_datos_confirmados(quote: Any) -> str:
    """Texto para el prompt del agente con lo que el operador ya contestó en el Paso 2.

    Sin esto el agente no veía nada de eso (el Paso 2 confirma con `answers: []`) y volvía a preguntar
    la localidad, la pileta, el zócalo y el material (banco G01-G06). Vacío si el Paso 2 no se confirmó."""
    bd = getattr(quote, "quote_breakdown", None) or {}
    if not bd.get("verified_context_analysis"):
        return ""
    ctx = contexto_desde_quote(quote)
    lineas: list[str] = []

    def _add(etq: str, v: Any) -> None:
        if not _vacio(v) and v is not None:
            lineas.append(f"- {etq}: {v}")

    _add("Cliente", ctx.get("client_name"))
    _add("Obra", ctx.get("project"))
    _add("Material de ESTE presupuesto", ctx.get("material"))
    _add("Localidad (flete)", ctx.get("localidad"))
    if ctx.get("anafe") is not None:
        lineas.append(f"- Anafe: {'sí' if ctx['anafe'] else 'no'}")
    spa = servicios_del_quote(ctx.get("servicios_por_ambiente"), bd)
    if spa:
        for clave, r in spa.items():
            if isinstance(r, dict):
                partes = [f"{k}: {v}" for k, v in r.items() if k != "clave" and not _vacio(v)]
                lineas.append(f"- {clave.title()}: " + ", ".join(partes))
    else:
        _add("Pileta", ctx.get("pileta"))
        _add("Zócalo", ctx.get("zocalo"))
    if ctx.get("colocacion") is not None:
        lineas.append(f"- Colocación: {'sí' if ctx['colocacion'] else 'no'}")
    _add("Plazo", ctx.get("plazo"))
    if not lineas:
        return ""
    return (
        "## DATOS CONFIRMADOS EN EL PASO 2 — NO LOS VUELVAS A PREGUNTAR\n"
        "El operador ya contestó esto en el formulario (Paso 2). Esta lista MANDA sobre cualquier regla anterior que "
        "diga de preguntar la pileta, el zócalo, el anafe, la localidad, el material, el cliente o la colocación: "
        "usalo tal cual en el cálculo, no lo preguntes de nuevo ni pidas confirmarlo. "
        "Preguntá solo lo que NO figure acá y sea imprescindible.\n" + "\n".join(lineas)
    )
