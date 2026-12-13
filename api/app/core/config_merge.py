"""Mezcla de claves nuevas de `catalog/config.json` hacia la config guardada en la base."""
from __future__ import annotations

import copy

# Colecciones cuyas claves son DATOS que el taller agrega o borra (localidades, alias, ambientes).
# Se copian enteras solo si faltan: si el taller borró una localidad, no vuelve en el próximo arranque.
NO_RECURSIVAS = frozenset({
    "zone_aliases",
    "material_aliases",
    "contexto.ambientes",
    "ambientes_extra",
    "materials.plate_material_map",
})


def agregar_claves_nuevas(db: dict, archivo: dict, ruta: str = "") -> list[str]:
    """Agrega a `db` (en el lugar) lo que el archivo tiene y la base no, a cualquier profundidad.

    Nunca pisa un valor que ya está en la base (lo que editó el taller gana). Las listas y los valores
    simples no se tocan. Devuelve las rutas agregadas, para el log.
    """
    agregadas: list[str] = []
    for k, v in archivo.items():
        r = f"{ruta}{k}"
        if k not in db:
            db[k] = copy.deepcopy(v)
            agregadas.append(r)
        elif isinstance(db[k], dict) and isinstance(v, dict) and r not in NO_RECURSIVAS:
            agregadas += agregar_claves_nuevas(db[k], v, r + ".")
    return agregadas
