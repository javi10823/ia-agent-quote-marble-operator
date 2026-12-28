"""Vigía: avisos de medidas raras. Motor puro (sin base, sin IA): avisa y nunca cambia un número. Las alertas «info» solo se muestran; las «confirmar» piden la confirmación del operador antes de emitir.

Las reglas viven en la clave `vigia` de la config editable (`company_config`); `cfg` permite inyectarlas en
los tests. Cada alerta es un dict:
    {codigo, pieza_id | None, ambiente | None, texto, valor, min, max}
Códigos: AMBIENTE_M2, LARGO_PIEZA, PROFUNDIDAD, PLACA, PRECIO_CATALOGO, COBRADO_DISTINTO,
M2_FALTAN, LECTURA_CONFLICTO.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Any

from app.core import company_config
from app.modules.quote_engine.context_requirements import _sin_acentos, ambientes_config, normalizar_ambiente


@dataclass
class ReglasVigia:
    """Las reglas del vigía ya leídas (para inyectar en tests)."""
    activo: bool = True
    rango_ambiente: Any = company_config.rango_ambiente          # clave -> (m2_min, m2_max, largo_max) | None
    prof: tuple[float, float] = (0.20, 1.40)
    sin_control: list[str] = field(default_factory=list)
    placa_natural: tuple[float, float] = (2.90, 1.70)
    tolerancia_pct: float = 15.0
    dos_tramos_desde: float = 3.0
    placas: dict | None = None        # tipo de placa -> {"largo", "ancho"}
    mapa_placas: dict | None = None   # material -> tipo de placa


def _reglas_de_config() -> ReglasVigia:
    return ReglasVigia(
        activo=company_config.vigia_activo(),
        prof=company_config.prof_rango(),
        sin_control=company_config.palabras_sin_control_profundidad(),
        placa_natural=company_config.placa_natural(),
        tolerancia_pct=company_config.tolerancia_precio_pct(),
        dos_tramos_desde=company_config.dos_tramos_desde_m(),
        placas=company_config.get("plate_sizes", {}) or {},
        mapa_placas=company_config.get("materials.plate_material_map", {}) or {},
    )


# ── Formato ──

def _num(x: Any) -> float | None:
    """Número de un campo que puede venir pelado o como {valor: n}; None si no hay medida usable."""
    if isinstance(x, dict):
        x = x.get("valor")
    if isinstance(x, bool) or not isinstance(x, (int, float)) or x != x:
        return None
    return float(x)


def _fmt(x: float, dec: int = 2) -> str:
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _etiqueta(clave: str) -> str:
    return str((ambientes_config().get(clave) or {}).get("etiqueta") or clave).lower()


def _articulo(etiqueta: str) -> str:
    return "la" if etiqueta.endswith("a") else "el"


def _alerta(codigo, texto, valor, mn, mx, pieza_id=None, ambiente=None) -> dict:
    """`severidad`: «info» solo se muestra; «confirmar» pide la confirmación del operador antes de emitir (config
    `vigia.severidad`). `clave` identifica ESTA anomalía (código + pieza + valor): si la medida cambia, la clave cambia
    y la confirmación anterior ya no vale."""
    return {"codigo": codigo, "pieza_id": pieza_id, "ambiente": ambiente, "texto": texto, "valor": valor, "min": mn, "max": mx,
            "severidad": company_config.vigia_severidad(codigo),
            "clave": f"{codigo}|{pieza_id or ''}|{json.dumps(valor)}"}


# ── Métricas ──

# El lector de planos a veces tipa el sector con la forma de la mesada («l», «u», «recta») y no con el
# ambiente. Igual que el resto del sistema (pending_questions._is_cocina_work), eso cuenta como cocina.
_TIPOS_FORMA = {"l", "u", "c", "g", "recta", "recto", "lineal", "paralela", "en l", "en u", "en c", "en g"}


def _ambiente_del_sector(tipo: Any) -> str:
    clave = normalizar_ambiente(tipo)
    if clave != "_otro":
        return clave
    t = _sin_acentos(str(tipo or "")).strip().replace("_", " ").replace("-", " ")
    if t == "banio":
        return "bano"
    return "cocina" if t in _TIPOS_FORMA else clave


def _n_zocalos_y_faldones(t: dict) -> int:
    """Cuántas filas extra (zócalos/alzadas y faldones) le saca al tramo el despiece de la pantalla."""
    n = 0
    for z in t.get("zocalos") or []:
        if isinstance(z, dict) and z.get("ml") is not None and z.get("alto_m") is not None:
            try:
                float(z["ml"]), float(z["alto_m"])
                n += 1
            except (TypeError, ValueError):
                pass
    for f in t.get("frentin") or []:
        if isinstance(f, dict):
            try:
                float(f.get("ml")), float(f.get("alto_m"))
                n += 1
            except (TypeError, ValueError):
                pass
    return n

def metricas_despiece(dual_read: dict | None) -> dict:
    """m² por ambiente (largo × ancho × cantidad de cada tramo, sin zócalos) y las piezas con su ambiente.

    {"m2_por_ambiente": {clave: m2}, "piezas": [{id, nombre, ambiente, largo, ancho, cantidad, m2}]}
    Las piezas sin largo o ancho no se cuentan.
    """
    m2: dict[str, float] = {}
    piezas: list[dict] = []
    vistas = 0   # filas que ya muestra la pantalla: el id de un tramo sin id es «t{vistas + 1}», igual que en GET /pieces
    for sec in ((dual_read or {}).get("sectores") or []):
        if not isinstance(sec, dict):
            continue
        amb = _ambiente_del_sector(sec.get("tipo"))
        for t in sec.get("tramos") or []:
            if not isinstance(t, dict):
                continue
            id_pantalla = str(t.get("id") or f"t{vistas + 1}")
            vistas += 1 + _n_zocalos_y_faldones(t)
            largo, ancho = _num(t.get("largo_m")), _num(t.get("ancho_m"))
            if not largo or not ancho or largo <= 0 or ancho <= 0:
                continue
            cant = _num(t.get("quantity", t.get("cantidad"))) or 1.0
            cant = cant if cant >= 1 else 1.0
            area = largo * ancho * cant
            m2[amb] = m2.get(amb, 0.0) + area
            piezas.append({
                "id": id_pantalla,
                "nombre": str(t.get("descripcion") or "").strip() or "Mesada",
                "ambiente": amb, "largo": largo, "ancho": ancho, "cantidad": cant, "m2": area,
            })
    return {"m2_por_ambiente": m2, "piezas": piezas}


# ── Placa ──

def _placa_del_material(material: str, r: ReglasVigia) -> tuple[float, float]:
    """(largo, ancho) de la placa: sintéticos por `plate_sizes` + `plate_material_map`; si no, la de piedra natural."""
    m = _sin_acentos(material)
    for clave, tipo in (r.mapa_placas or {}).items():
        p = (r.placas or {}).get(tipo) or {}
        if _sin_acentos(str(clave)) in m and p.get("largo") and p.get("ancho"):
            return (float(p["largo"]), float(p["ancho"]))
    return r.placa_natural


def _alerta_placa(p: dict, material: str, es_edificio: bool, r: ReglasVigia) -> dict | None:
    pl, pa = _placa_del_material(material, r)
    grande, chico = max(p["largo"], p["ancho"]), min(p["largo"], p["ancho"])
    pgrande, pchico = max(pl, pa), min(pl, pa)
    if p["largo"] >= r.dos_tramos_desde and not es_edificio:
        # Se hace en 2 tramos: el largo se parte; solo avisa si el ancho no entra o ni en 2 tramos alcanza.
        entra = chico <= pchico and grande <= 2 * pgrande
    else:
        entra = chico <= pchico and grande <= pgrande
    if entra:
        return None
    texto = (f"Revisá: “{p['nombre']}” ({_fmt(p['largo'])} × {_fmt(p['ancho'])} m) no entra en una placa de "
             f"{material} ({_fmt(pl)} × {_fmt(pa)} m).")
    return _alerta("PLACA", texto, [p["largo"], p["ancho"]], None, [pl, pa], p["id"], p["ambiente"])


# ── Reglas ──

def alertas_despiece(dual_read: dict | None, material: str | None, es_edificio: bool, cfg: ReglasVigia | None = None) -> list[dict]:
    """Avisos sobre el despiece: m² por ambiente, largo, profundidad y placa. `[]` si el vigía está apagado."""
    r = cfg or _reglas_de_config()
    if not r.activo:
        return []
    met = metricas_despiece(dual_read)
    out: list[dict] = []
    if not es_edificio:
        for amb, m2 in met["m2_por_ambiente"].items():
            rango = r.rango_ambiente(amb)
            if not rango:
                continue
            mn, mx, _ = rango
            v = round(m2, 6)
            if v < mn or v > mx:
                et = _etiqueta(amb)
                out.append(_alerta("AMBIENTE_M2",
                    f"Revisá: {_articulo(et)} {et} dio {_fmt(m2)} m²; lo normal es entre {_fmt(mn)} y {_fmt(mx)} m².",
                    round(m2, 2), mn, mx, None, amb))
    pmin, pmax = r.prof
    sin_control = [_sin_acentos(w) for w in r.sin_control]
    for p in met["piezas"]:
        rango = r.rango_ambiente(p["ambiente"])
        if rango and round(p["largo"], 6) > rango[2]:
            et = _etiqueta(p["ambiente"])
            out.append(_alerta("LARGO_PIEZA",
                f"Revisá: “{p['nombre']}” mide {_fmt(p['largo'])} m de largo; en {et} lo normal es hasta {_fmt(rango[2])} m.",
                p["largo"], None, rango[2], p["id"], p["ambiente"]))
        desc = _sin_acentos(p["nombre"])
        if not any(w in desc for w in sin_control) and (round(p["ancho"], 6) < pmin or round(p["ancho"], 6) > pmax):
            out.append(_alerta("PROFUNDIDAD",
                f"Revisá: “{p['nombre']}” tiene {_fmt(p['ancho'])} m de profundidad; lo normal es entre {_fmt(pmin)} y {_fmt(pmax)} m.",
                p["ancho"], pmin, pmax, p["id"], p["ambiente"]))
        if material:
            a = _alerta_placa(p, material, es_edificio, r)
            if a:
                out.append(a)
    return out


def alertas_calculo(breakdown: dict | None, precio_catalogo: float | None, cfg: ReglasVigia | None = None) -> list[dict]:
    """Aviso de precio del material contra el catálogo (con IVA), fuera de ±tolerancia. Sin uno de los dos, no avisa."""
    r = cfg or _reglas_de_config()
    if not r.activo:
        return []
    precio = _num((breakdown or {}).get("material_price_unit"))
    cat = _num(precio_catalogo)
    if not precio or not cat or precio <= 0 or cat <= 0:
        return []
    dif = (precio - cat) / cat * 100
    if round(abs(dif), 6) <= r.tolerancia_pct:
        return []
    moneda = str((breakdown or {}).get("material_currency") or "USD").upper()
    dec = 0
    mas_menos = "más" if dif > 0 else "menos"
    texto = (f"Revisá: el material está a {moneda} {_fmt(precio, dec)}/m², {_fmt(abs(dif), 0)} % {mas_menos} que en el "
             f"catálogo ({moneda} {_fmt(cat, dec)}/m²).")
    t = r.tolerancia_pct / 100
    return [_alerta("PRECIO_CATALOGO", texto, precio, cat * (1 - t), cat * (1 + t))]


logger = logging.getLogger(__name__)


def alertas_cobrado(bd: dict | None, cfg: ReglasVigia | None = None) -> list[dict]:
    """Avisos de lo que se cobra distinto del despiece confirmado (ver cobrado_vs_confirmado). Si la comparación se
    cae lo registra y no avisa: no inventa un bloqueo ni se lleva puestos los demás avisos."""
    try:
        if not (cfg or _reglas_de_config()).activo:
            return []
        from app.modules.quote_engine.cobrado_vs_confirmado import diferencias

        return [_alerta("COBRADO_DISTINTO", f"Revisá: {texto}", valor, None, None) for texto, valor in diferencias(bd)]
    except Exception:  # noqa: BLE001
        logger.warning("vigia: no se pudo comparar lo cobrado con el despiece confirmado", exc_info=True)
        return []


def _m2_del_despiece(dual: dict) -> float:
    """Mesadas + zócalos, como el aviso de la lectura (`dual_reader._check_m2`), contando la cantidad. Los zócalos
    sacados a propósito («No lleva») también cuentan: el plano los incluye y no falta nada."""
    total = 0.0
    for sec in dual.get("sectores") or []:
        for t in (sec or {}).get("tramos") or []:
            m2, largo, ancho = _num(t.get("m2")) or 0, _num(t.get("largo_m")), _num(t.get("ancho_m"))
            # El m² puede venir por unidad (lector, edición) o ya por la cantidad (texto).
            por_unidad = largo is None or ancho is None or abs(m2 - largo * ancho) <= 0.01
            total += m2 * ((_num(t.get("quantity")) or 1) if por_unidad else 1)
            for z in [*(t.get("zocalos") or []), *(t.get("zocalos_guardados") or [])]:
                total += max(_num(z.get("ml")) or 0, 0) * (_num(z.get("alto_m")) or 0) * (_num(z.get("quantity")) or 1)
    return total


def _alertas_m2_faltan(bd: dict, dual: dict) -> list[dict]:
    """El plano imprime sus m² y el despiece suma menos. No aplica en obras ni cuando el plano se repartió entre
    presupuestos: ahí cada uno lleva solo una parte."""
    impreso = _num(bd.get("dual_read_planilla_m2"))
    repartido = bd.get("reparto_plano") or dual.get("otros_presupuestos")   # `ambiente` solo lo lleva cualquier plano
    edificio = bool(bd.get("is_edificio")) or str(bd.get("tipo_obra") or "").lower() == "edificio"
    if not impreso or impreso <= 0 or repartido or edificio:
        return []
    total = _m2_del_despiece(dual)
    if total <= 0 or (impreso - total) / impreso * 100 < company_config.tolerancia_m2_pct():
        return []
    texto = (f"Revisá: el plano dice {_fmt(impreso)} m² y el despiece suma {_fmt(total)} m² "
             f"(faltan {_fmt(impreso - total)} m²). Puede faltar una pieza o un zócalo.")
    return [_alerta("M2_FALTAN", texto, [round(impreso, 2), round(total, 2)], impreso, None)]


def _alertas_conflicto(dual: dict) -> list[dict]:
    """Medidas en las que las dos lecturas del plano no coincidieron y nadie corrigió."""
    from app.modules.quote_engine.piece_review import tramo_review_reason, zocalo_review_reason

    out: list[dict] = []
    for sec in dual.get("sectores") or []:
        for t in (sec or {}).get("tramos") or []:
            nombre = str(t.get("descripcion") or "Mesada")
            manual = t.get("_manual") and not t.get("_from_text")
            campos = [t.get("largo_m"), t.get("ancho_m")]
            if not manual and any(isinstance(c, dict) and c.get("status") == "CONFLICTO" for c in campos):
                sin_valor = any(isinstance(c, dict) and c.get("valor") is None for c in campos)
                motivo = tramo_review_reason(t) or "Las dos lecturas del plano no coinciden"
                texto = f"Revisá: “{nombre}”. {motivo}." + (" Sin esa medida la pieza no se cobra." if sin_valor else "")
                out.append(_alerta("LECTURA_CONFLICTO", texto, [_num(c) for c in campos], None, None, t.get("id")))
            for z in t.get("zocalos") or []:
                if z.get("status") != "CONFLICTO" or z.get("ml") == 0:  # ml 0: el operador lo descartó
                    continue
                lado = str(z.get("lado") or "").strip()
                texto = f"Revisá: el zócalo {lado} de “{nombre}”. {zocalo_review_reason(z)}."
                out.append(_alerta("LECTURA_CONFLICTO", texto, [lado, _num(z.get("ml")), _num(z.get("alto_m"))],
                                   None, None, t.get("id")))
    return out


def plano_sin_leer(nombre: str, contenido: bytes, extras: list | None) -> dict | None:
    """Lo adjunto que la lectura visual no mira: las páginas que pasan el máximo y los otros PDF. Las fotos sueltas no se
    avisan (renders y «fotos del lugar»): de los archivos extra solo cuentan los PDF. Ante un error no avisa."""
    try:
        out: dict = {}
        if str(nombre or "").lower().endswith(".pdf"):
            import io
            import pdfplumber

            with pdfplumber.open(io.BytesIO(contenido)) as pdf:
                maximo = company_config.max_paginas_plano()
                if len(pdf.pages) > maximo:
                    out["paginas"] = [nombre, len(pdf.pages), maximo]
        archivos = [n for _b, n in extras or [] if str(n).lower().endswith(".pdf")]
        if archivos:
            out["archivos"] = archivos
        return out or None
    except Exception:  # noqa: BLE001
        logger.warning("vigia: no se pudo revisar qué quedó sin leer", exc_info=True)
        return None


def _alertas_plano(bd: dict) -> list[dict]:
    """Avisos (no piden confirmar) de lo que quedó sin medir y de lo confirmado que borró un plano nuevo."""
    out: list[dict] = []
    sin_leer = bd.get("plano_sin_leer") or {}
    if paginas := sin_leer.get("paginas"):
        leidas = "solo se leyó la primera" if len(paginas) < 3 else f"se leyeron las primeras {paginas[2]}"
        texto = (f"Revisá: “{paginas[0]}” tiene {paginas[1]} páginas y {leidas}. "
                 "Si hay piezas en las otras, agregalas a mano.")
        out.append(_alerta("PLANO_SIN_LEER", texto, paginas, None, None))
    if archivos := sin_leer.get("archivos"):
        texto = f"Revisá: no se midió {', '.join(archivos)}. Si tiene piezas, agregalas a mano."
        out.append(_alerta("PLANO_SIN_LEER", texto, archivos, None, None))
    if bd.get("plano_reemplazado"):
        texto = "Se cargó un plano de nuevo y se borraron las medidas que habías confirmado. Revisalas otra vez."
        out.append(_alerta("PLANO_REEMPLAZADO", texto, True, None, None))
    return out


def _alertas_repetidas(dual: dict) -> list[dict]:
    """Piezas que miden igual que otra de una página anterior: puede ser la misma dibujada dos veces."""
    out: list[dict] = []
    for sec in dual.get("sectores") or []:
        for t in (sec or {}).get("tramos") or []:
            if antes := t.get("repetida_de_pagina"):
                nombre = str(t.get("descripcion") or "Mesada")
                texto = (f"Revisá: “{nombre}” de la página {t.get('pagina')} mide igual que una de la página {antes}. "
                         "Si es la misma pieza, borrala para no cobrarla dos veces.")
                medidas = [_num(t.get("largo_m")), _num(t.get("ancho_m"))]
                out.append(_alerta("PIEZA_REPETIDA", texto, medidas, None, None, t.get("id")))
    return out


def alertas_lectura(bd: dict | None, cfg: ReglasVigia | None = None) -> list[dict]:
    """Lo que la lectura del plano dejó sin cerrar: m² de menos y conflictos. Como `alertas_cobrado`: solo avisa,
    calla si el cliente ya recibió el presupuesto y, si se cae, no inventa un bloqueo."""
    try:
        bd = bd if isinstance(bd, dict) else {}
        dual = bd.get("verified_measurements") or bd.get("dual_read_result")
        if bd.get("_enviado") or bd.get("_quote_mode") == "products_only":
            return []
        if not (cfg or _reglas_de_config()).activo:
            return []
        medidas = _alertas_m2_faltan(bd, dual) + _alertas_conflicto(dual) + _alertas_repetidas(dual) if isinstance(dual, dict) else []
        return _alertas_plano(bd) + medidas
    except Exception:  # noqa: BLE001
        logger.warning("vigia: no se pudo revisar la lectura del plano", exc_info=True)
        return []


def anomalias_para_emitir(bd: dict | None) -> list[dict]:
    """Anomalías del despiece guardado que piden confirmación humana y todavía no se confirmaron (`[]` si el vigía está
    apagado). Es la misma regla para todos los caminos de emisión (ver validation_tool.errores_que_bloquean_emision). Las informativas
    no entran: solo se muestran. Las confirmaciones viven en `bd["anomalias_confirmadas"]` (lista de claves)."""
    bd = bd if isinstance(bd, dict) else {}
    dual = bd.get("dual_read_result")
    es_edificio = bool(bd.get("is_edificio")) or str(bd.get("tipo_obra") or "").lower() == "edificio"
    confirmadas = set(bd.get("anomalias_confirmadas") or [])
    medidas = alertas_despiece(dual, bd.get("material_name"), es_edificio) if dual else []
    return [a for a in medidas + alertas_cobrado(bd) + alertas_lectura(bd)
            if a["severidad"] == "confirmar" and a["clave"] not in confirmadas]


def marca_de_alertas(alertas: list[dict] | None) -> dict:
    """La marca liviana que se guarda en `quotes.vigia`: cantidad, hasta 3 textos y cuándo se calculó."""
    al = list(alertas or [])
    return {
        "n": len(al),
        "textos": [str(a.get("texto") or "") for a in al[:3]],
        "at": datetime.now(timezone.utc).isoformat(),
    }


async def refrescar_marca(db, quote_id: str, alertas: list[dict] | None) -> None:
    """Guarda la marca «Revisar» del presupuesto (con 0 avisos guarda n=0). Nunca rompe ni bloquea:
    ante cualquier error lo registra y sigue. Hace su propio commit; llamarlo DESPUÉS del commit principal."""
    try:
        from sqlalchemy import update
        from app.models.quote import Quote

        marca = marca_de_alertas(alertas)   # antes de tocar la base: si falla, no hay nada que deshacer
        await db.execute(update(Quote).where(Quote.id == quote_id).values(vigia=marca))
        await db.commit()
    except Exception:
        logger.warning("vigia: no se pudo guardar la marca del presupuesto %s", quote_id, exc_info=True)
        try:
            await db.rollback()
        except Exception:
            pass
