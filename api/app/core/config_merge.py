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

# Listas TÉCNICAS que el código necesita completas: cuando el archivo trae un elemento nuevo que la base no tiene,
# se agrega al final (sin sacar ni reordenar nada de lo que el taller ya tiene). Si no, una clave nueva de la lista nunca
# llegaría a producción, donde la base ya tiene la lista vieja. Las demás listas siguen sin tocarse.
LISTAS_QUE_SE_COMPLETAN = frozenset({
    "contexto_por_ambiente.claves_que_sobreviven_al_calculo",
    "contexto_por_ambiente.dudas.pileta.opciones",
})


def agregar_claves_nuevas(db: dict, archivo: dict, ruta: str = "") -> list[str]:
    """Agrega a `db` (en el lugar) lo que el archivo tiene y la base no, a cualquier profundidad.

    Nunca pisa un valor que ya está en la base (lo que editó el taller gana). Las listas y los valores
    simples no se tocan, salvo las de LISTAS_QUE_SE_COMPLETAN (solo agrega lo que falta). Devuelve las rutas agregadas, para el log.
    """
    agregadas: list[str] = []
    for k, v in archivo.items():
        r = f"{ruta}{k}"
        if k not in db:
            db[k] = copy.deepcopy(v)
            agregadas.append(r)
        elif isinstance(db[k], dict) and isinstance(v, dict) and r not in NO_RECURSIVAS:
            agregadas += agregar_claves_nuevas(db[k], v, r + ".")
        elif isinstance(db[k], list) and isinstance(v, list) and r in LISTAS_QUE_SE_COMPLETAN:
            faltan = [x for x in v if x not in db[k]]
            if faltan:
                db[k].extend(copy.deepcopy(faltan))
                agregadas.append(f"{r} (+{len(faltan)})")
    return agregadas
