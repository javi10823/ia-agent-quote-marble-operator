"""Shared config.json reader — single source of truth for business parameters."""

import json
import logging
import time
from pathlib import Path
from typing import Any

_cache: dict | None = None
# Con varios procesos (uvicorn --workers), el PUT de Configuración solo limpia el caché del proceso que
# lo atendió. Para que los demás se pongan al día sin reiniciar, el caché vence a los pocos segundos.
# Un caché puesto a mano (tests) no tiene hora y no vence.
CACHE_TTL_SEGUNDOS = 15
_cache_ts: float | None = None
_CONFIG_PATH = Path(__file__).parent.parent.parent / "catalog" / "config.json"


def get_config() -> dict:
    """Load config from DB first, file fallback. Returns full config dict."""
    global _cache, _cache_ts
    if _cache is not None:
        if _cache_ts is None or time.monotonic() - _cache_ts < CACHE_TTL_SEGUNDOS:
            return _cache
        _cache = None
    # Try DB first (matches catalog_tool pattern)
    try:
        from sqlalchemy import create_engine, text
        from app.core.config import settings
        sync_url = settings.DATABASE_URL.replace("+asyncpg", "").replace("postgresql+asyncpg", "postgresql")
        eng = create_engine(sync_url)
        with eng.connect() as conn:
            result = conn.execute(text("SELECT content FROM catalogs WHERE name = 'config'"))
            row = result.first()
            if row:
                data = json.loads(row[0]) if isinstance(row[0], str) else row[0]
                _cache = data
                _cache_ts = time.monotonic()
                eng.dispose()
                return _cache
        eng.dispose()
    except Exception as e:
        logging.debug(f"DB config read failed, falling back to file: {e}")
    # Fallback to file
    try:
        _cache = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        logging.error(f"Failed to load config.json: {e}")
        _cache = {}
    _cache_ts = time.monotonic()
    return _cache


def invalidate_config_cache():
    """Clear cached config — call after config.json is updated."""
    global _cache, _cache_ts
    _cache = None
    _cache_ts = None


def get(path: str, default: Any = None) -> Any:
    """Get a nested config value by dot-separated path.

    Example: get("iva.multiplier") → 1.21
    """
    config = get_config()
    keys = path.split(".")
    val = config
    for k in keys:
        if isinstance(val, dict):
            val = val.get(k)
        elif isinstance(val, list) and k.isdigit() and int(k) < len(val):
            val = val[int(k)]   # «delivery_days.tiers.0.days»: un lugar de una lista
        else:
            return default
        if val is None:
            return default
    return val


# ── Valores por defecto del taller (editables en /configuracion; el respaldo es el valor de siempre) ──

def forma_pago_por_defecto() -> str:
    """Forma de pago cuando el brief no dice nada (`defaults.forma_pago`)."""
    v = get("defaults.forma_pago", None)
    return str(v) if v else "Contado"


def plazo_por_defecto() -> str:
    """Plazo corto, como «30 días», desde `delivery_days.default` (días)."""
    v = get("delivery_days.default", None)
    try:
        return f"{int(v)} días"
    except (TypeError, ValueError):
        return "30 días"


def localidad_por_defecto() -> str:
    """Zona de flete cuando no hay localidad (`defaults.localidad_por_defecto`), en minúscula."""
    v = get("defaults.localidad_por_defecto", None)
    return str(v).lower().strip() if v else "rosario"


# ── Reglas numéricas del taller (editables en /configuracion; el respaldo es el valor de siempre) ──
# Cada número se lee desde UN solo lugar. Si el valor guardado es inválido (no numérico o fuera de rango)
# se usa el de siempre y se avisa en el log: un dedazo en la pantalla no puede romper un presupuesto.

def _numero(ruta: str, defecto: float, minimo: float, maximo: float) -> float:
    v = get(ruta, None)
    try:
        f = float(v)
        if isinstance(v, bool) or f != f or not (minimo <= f <= maximo):
            raise ValueError
        return f
    except (TypeError, ValueError):
        if v is not None:
            logging.warning(f"Config inválida {ruta}={v!r}: se usa {defecto}")
        return defecto


def divisor_descuento_edificio() -> float:
    """Descuento de edificio: el unitario se DIVIDE por este número (1 + `discount.building_percentage`/100 → 1,18)."""
    return 1 + _numero("discount.building_percentage", 18, 0.0, 90.0) / 100


def precio_unitario_edificio(precio_unitario: float, currency: str) -> int:
    """Unitario por m² con el descuento de edificio: precio c/IVA ÷ 1,18 (como los emitidos 019, 020, 023).

    USD se trunca (floor) y ARS se redondea, igual que el precio c/IVA del catálogo. Se hace con Decimal para
    que un entero exacto (118 ÷ 1,18 = 100) no caiga a 99 por el error del float."""
    from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

    cociente = Decimal(str(precio_unitario)) / Decimal(str(divisor_descuento_edificio()))
    modo = ROUND_FLOOR if (currency or "").upper() == "USD" else ROUND_HALF_UP
    return int(cociente.quantize(Decimal("1"), rounding=modo))


def fletes_edificio_por_defecto() -> int:
    """Edificio: cantidad de viajes de flete por defecto (`building.fletes_por_defecto`, 4), sin depender de las piezas.

    Decisión del dueño 18/12/2026: «conservador, 4 siempre; después el operador edita o agrega más»."""
    return int(_numero("building.fletes_por_defecto", 4, 1, 50))


def divisor_mano_de_obra_edificio() -> float:
    """Edificios: la mano de obra (menos el flete) se divide por este número (`building.divisor_mano_de_obra`, 1.05)."""
    return _numero("building.divisor_mano_de_obra", 1.05, 1.0, 1.5)


def fraccion_sobrante() -> float:
    """Qué parte del desperdicio se cobra como SOBRANTE (`merma.fraccion_sobrante`, 0.5 = la mitad)."""
    return _numero("merma.fraccion_sobrante", 0.5, 0.0, 1.0)


def fraccion_pulido_extra() -> float:
    """Pulido de cantos extra en fletes lejanos, como fracción del flete (`flete.fraccion_pulido_extra`, 0.5)."""
    return _numero("flete.fraccion_pulido_extra", 0.5, 0.0, 1.0)


def regrueso_alto_m() -> float:
    """Metros de material que suma cada metro lineal de regrueso (`measurements.regrueso_alto_m`, 0.05 = 5 cm)."""
    return _numero("measurements.regrueso_alto_m", 0.05, 0.01, 0.20)


def dos_tramos_desde_m() -> float:
    """Desde qué largo (m) una mesada se aclara «SE REALIZA EN 2 TRAMOS» (`measurements.dos_tramos_desde_m`, 3.0)."""
    return _numero("measurements.dos_tramos_desde_m", 3.0, 1.5, 6.0)


def rango_descuento_operador() -> tuple[int, int]:
    """Mínimo y máximo (%) de un descuento escrito por el operador (`discount.operador_min_pct` / `operador_max_pct`)."""
    mn = int(_numero("discount.operador_min_pct", 1, 0, 99))
    mx = int(_numero("discount.operador_max_pct", 50, 1, 99))
    return (mn, mx) if mn <= mx else (1, 50)


def sku_mano_de_obra(servicio: str, sinterizado: bool = False) -> str:
    """Código de `labor.json` de un servicio de mano de obra (`labor_skus.<servicio>`).

    Con material sinterizado se usa el código `sinterizado` (si el servicio lo tiene); si la config falta o está
    mal, valen los de `catalog/config.json` (la copia de siempre).
    """
    clave = "sinterizado" if sinterizado else "normal"
    for fuente in (get(f"labor_skus.{servicio}", None), _archivo().get("labor_skus", {}).get(servicio)):
        if isinstance(fuente, dict):
            v = fuente.get(clave) if sinterizado else fuente.get("normal")
            if sinterizado and not (isinstance(v, str) and v.strip()):
                v = fuente.get("normal")
            if isinstance(v, str) and v.strip():
                return v.strip()
    raise KeyError(f"labor_skus.{servicio}")


def _archivo() -> dict:
    return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))


# ── Vigía: avisos de medidas raras (clave `vigia`; editables en /configuracion; solo avisan, no bloquean) ──

_VIGIA_AMBIENTES = {   # (m2_min, m2_max, largo_max): el respaldo de siempre
    "cocina": (1.5, 8.0, 5.5), "bano": (0.2, 2.5, 2.2), "lavadero": (0.3, 2.5, 2.5),
    "quincho": (0.5, 6.0, 4.5), "isla": (0.8, 4.0, 3.5),
}
_VIGIA_SIN_CONTROL = ("alzada", "frentin", "frentín", "faldon", "faldón", "pata", "zocalo", "zócalo", "regrueso")


def vigia_activo() -> bool:
    """¿Los avisos de medidas raras están prendidos? (`vigia.activo`; si el valor no es sí/no, prendidos)."""
    v = get("vigia.activo", None)
    return v if isinstance(v, bool) else True


_VIGIA_SEVERIDAD = {"LARGO_PIEZA": "confirmar", "PLACA": "confirmar", "COBRADO_DISTINTO": "confirmar",
                   "M2_FALTAN": "confirmar", "LECTURA_CONFLICTO": "confirmar",
                   "PIEZA_REPETIDA": "confirmar"}   # el resto: informativa


def vigia_severidad(codigo: str) -> str:
    """«info» (solo se muestra) o «confirmar» (el operador la confirma antes de emitir) para un código del vigía
    (`vigia.severidad.<CODIGO>`). Un valor inválido o ausente vale el de siempre."""
    v = get("vigia.severidad", None)
    if isinstance(v, dict) and v.get(codigo) in ("info", "confirmar"):
        return v[codigo]
    return _VIGIA_SEVERIDAD.get(codigo, "info")


def rango_ambiente(clave: str) -> tuple[float, float, float] | None:
    """(m² mínimo, m² máximo, largo máximo por pieza) del ambiente, o None si ese ambiente no tiene rango.

    Si lo guardado es inválido (no numérico, fuera de rango o mínimo ≥ máximo) vale el de siempre.
    """
    respaldo = _VIGIA_AMBIENTES.get(clave)
    ruta = f"vigia.ambientes.{clave}"
    if respaldo is None and not isinstance(get(ruta, None), dict):
        return None
    d = respaldo or (1.0, 10.0, 5.0)
    mn = _numero(f"{ruta}.m2_min", d[0], 0.0, 100.0)
    mx = _numero(f"{ruta}.m2_max", d[1], 0.0, 100.0)
    lg = _numero(f"{ruta}.largo_max", d[2], 0.1, 20.0)
    if mn >= mx:
        if respaldo is None:
            return None
        logging.warning(f"Config inválida {ruta}: m2_min ≥ m2_max, se usan los de siempre")
        return respaldo
    return (mn, mx, lg)


def prof_rango() -> tuple[float, float]:
    """(profundidad mínima, máxima) en metros que no se considera rara."""
    mn = _numero("vigia.profundidad_min", 0.20, 0.0, 5.0)
    mx = _numero("vigia.profundidad_max", 1.40, 0.0, 5.0)
    if mn >= mx:
        logging.warning("Config inválida vigia.profundidad: mínima ≥ máxima, se usan las de siempre")
        return (0.20, 1.40)
    return (mn, mx)


def palabras_sin_control_profundidad() -> list[str]:
    """Piezas cuya profundidad no se controla (alzadas, frentines, faldones…), en minúscula."""
    v = get("vigia.sin_control_profundidad", None)
    if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
        return [x.strip().lower() for x in v if x.strip()]
    return list(_VIGIA_SIN_CONTROL)


def placa_natural() -> tuple[float, float]:
    """(largo, ancho) en metros de la placa de piedra natural, para saber si una pieza entra. Provisorio."""
    return (_numero("vigia.placa_natural_largo", 2.90, 0.5, 10.0), _numero("vigia.placa_natural_ancho", 1.70, 0.5, 10.0))


def tolerancia_precio_pct() -> float:
    """Cuánto puede alejarse un precio del catálogo antes de avisar (% de diferencia)."""
    return _numero("vigia.tolerancia_precio_pct", 15.0, 0.0, 100.0)


def max_paginas_plano() -> int:
    """Hasta cuántas páginas de un PDF de plano se leen."""
    return int(_numero("ai_engine.max_paginas_plano", 6, 1, 20))


def tolerancia_m2_pct() -> float:
    """Cuánto menos que los m² impresos en el plano puede sumar el despiece antes de avisar (%)."""
    return _numero("vigia.tolerancia_m2_pct", 1.5, 0.0, 100.0)


# ── Datos de la IA (clave `datos_ia`): casos verificados para medir y comparar modelos ──

def datos_ia_min_libre_mb() -> float:
    """Espacio libre mínimo (MB) del volumen para copiar los planos de un caso; por debajo, solo se guardan los datos."""
    return _numero("datos_ia.min_libre_mb", 500.0, 0.0, 1_000_000.0)


# ── ¿Conviene un modelo propio? (clave `modelo_propio`): umbrales de la pantalla «Datos de la IA» ──

def modelo_propio_casos_minimos() -> int:
    """Casos verificados que hacen falta para evaluar un modelo propio (`modelo_propio.casos_minimos`, 400)."""
    return int(_numero("modelo_propio.casos_minimos", 400, 1, 1_000_000))


def modelo_propio_meses_estancado() -> int:
    """Cuántos meses válidos se miran para decir que la IA dejó de mejorar (`modelo_propio.meses_estancado`, 3)."""
    return int(_numero("modelo_propio.meses_estancado", 3, 2, 24))


def modelo_propio_mejora_minima_pp() -> float:
    """Puntos de mejora del % corregido por debajo de los cuales se considera estancado (`modelo_propio.mejora_minima_pp`, 2)."""
    return _numero("modelo_propio.mejora_minima_pp", 2.0, 0.0, 100.0)


def modelo_propio_casos_min_por_mes() -> int:
    """Casos verificados que tiene que tener un mes para que su % corregido cuente (`modelo_propio.casos_min_por_mes`, 20)."""
    return int(_numero("modelo_propio.casos_min_por_mes", 20, 1, 100_000))


def modelo_propio_costo_hosting_mensual_usd() -> float:
    """Lo que costaría por mes hostear un modelo propio, en USD (`modelo_propio.costo_hosting_mensual_usd`, 300, provisorio)."""
    return _numero("modelo_propio.costo_hosting_mensual_usd", 300.0, 0.0, 1_000_000.0)


def modelo_propio_factor_costo() -> float:
    """Cuántas veces el hosting tiene que costar leer planos para que convenga (`modelo_propio.factor_costo`, 1.5)."""
    return _numero("modelo_propio.factor_costo", 1.5, 0.1, 100.0)
