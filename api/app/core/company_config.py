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
