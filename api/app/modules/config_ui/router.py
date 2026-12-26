"""`/api/config/campos`: los campos editables de Configuración, declarados en `campos.py`.

GET  → secciones + campos con su valor vigente (config viva, o el default si la clave no está).
PATCH → guarda SOLO las rutas que llegan, validadas contra el esquema, sobre la config actual de la base.
        No pisa nada más (a diferencia del PUT del bloque entero) y deja un backup antes de escribir.
"""
from __future__ import annotations

import copy

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core import company_config
from app.modules.config_ui.campos import CAMPOS, DERIVADOS, POR_RUTA, SECCIONES, validar

router = APIRouter(tags=["config-ui"])


class CambiosRequest(BaseModel):
    cambios: dict[str, object]  # {ruta: valor}


def _valor_actual(ruta: str, defecto: object) -> object:
    v = company_config.get(ruta, None)
    return defecto if v is None else v


@router.get("/config/campos", summary="Campos editables de Configuración con su valor vigente")
async def listar_campos() -> dict:
    return {
        "secciones": [{"id": s.id, "titulo": s.titulo, "abierta": s.abierta} for s in SECCIONES],
        "campos": [
            {
                "id": c.id, "ruta": c.ruta, "seccion": c.seccion, "etiqueta": c.etiqueta, "tipo": c.tipo,
                "ayuda": c.ayuda, "minimo": c.minimo, "maximo": c.maximo, "paso": c.paso,
                "defecto": c.defecto, "oculto": c.oculto, "valor": _valor_actual(c.ruta, c.defecto),
            }
            for c in CAMPOS
        ],
    }


def _existe_en_catalogo(catalogo: str, codigo: object) -> bool:
    from app.modules.agent.tools.catalog_tool import catalog_lookup   # se importa acá: evita ciclos

    return bool(catalog_lookup(catalogo, str(codigo)).get("found"))


def _poner(config: dict, ruta: str, valor: object) -> None:
    """Escribe en una ruta con puntos; un número en la ruta es un lugar de una lista (`tiers.0.days`)."""
    *padres, hoja = ruta.split(".")
    nodo: object = config
    for k in padres:
        if isinstance(nodo, list):
            nodo = nodo[int(k)]
            continue
        if not isinstance(nodo.get(k), (dict, list)):
            nodo[k] = {}
        nodo = nodo[k]
    if isinstance(nodo, list):
        nodo[int(hoja)] = valor
    else:
        nodo[hoja] = valor


def _errores_vigia(vigia: object, tocados: set[str]) -> dict[str, str]:
    """Cada «mínimo» tiene que ser menor que su «máximo» (m² por ambiente y profundidad), mirando lo que quedaría guardado."""
    if not isinstance(vigia, dict):
        return {}
    errores: dict[str, str] = {}
    pares = [(f"vigia.ambientes.{k}.m2_min", f"vigia.ambientes.{k}.m2_max", (v or {}).get("m2_min"), (v or {}).get("m2_max"),
              "los m² mínimos tienen que ser menores que los máximos")
             for k, v in (vigia.get("ambientes") or {}).items() if isinstance(v, dict) or v is None]
    pares.append(("vigia.profundidad_min", "vigia.profundidad_max", vigia.get("profundidad_min"), vigia.get("profundidad_max"),
                  "la profundidad mínima tiene que ser menor que la máxima"))
    for rmin, rmax, vmin, vmax, msg in pares:
        if not ({rmin, rmax} & tocados):
            continue   # no se tocó este par: una base vieja con un par raro no frena otros cambios
        if isinstance(vmin, (int, float)) and isinstance(vmax, (int, float)) and not vmin < vmax:
            errores[rmin if rmin in tocados else rmax] = msg
    return errores


@router.patch("/config/campos", summary="Guardar cambios de campos de Configuración (solo esas rutas)")
async def guardar_campos(body: CambiosRequest) -> dict:
    if not body.cambios:
        raise HTTPException(status_code=422, detail={"errores": {"cambios": "no hay nada para guardar"}})
    errores: dict[str, str] = {}
    limpios: dict[str, object] = {}
    for ruta, valor in body.cambios.items():
        campo = POR_RUTA.get(ruta)
        if campo is None:
            errores[ruta] = "este campo no se puede editar desde Configuración"
            continue
        try:
            limpios[ruta] = validar(campo, valor)
        except ValueError as e:
            errores[ruta] = str(e)
            continue
        if campo.catalogo == "labor" and not _existe_en_catalogo(campo.catalogo, limpios[ruta]):
            errores[ruta] = f"ese código no existe en el catálogo «{campo.catalogo}»"
    if errores:
        raise HTTPException(status_code=422, detail={"errores": errores})

    # Se importa acá para evitar ciclos (catalog.router importa agent.tools).
    from app.modules.catalog import router as cat

    actual = await cat._load_from_db("config")
    if not isinstance(actual, dict):
        raise HTTPException(status_code=500, detail="No se pudo leer la configuración actual")
    nuevo = copy.deepcopy(actual)
    for ruta, valor in limpios.items():
        _poner(nuevo, ruta, valor)
        for destino, f in DERIVADOS.get(ruta, []):
            _poner(nuevo, destino, f(valor))
    tramos = (nuevo.get("delivery_days") or {}).get("tiers") or []
    if len(tramos) >= 2 and not tramos[0].get("max_m2", 0) < tramos[1].get("max_m2", 0):
        raise HTTPException(status_code=422, detail={"errores": {
            "delivery_days.tiers.0.max_m2": "el primer tramo tiene que terminar antes que el segundo"}})
    errores_vigia = _errores_vigia(nuevo.get("vigia"), set(limpios))
    if errores_vigia:
        raise HTTPException(status_code=422, detail={"errores": errores_vigia})
    zonas = {str(z).strip().lower() for z in (actual.get("zone_aliases") or {})}
    for ruta, valor in limpios.items():
        if POR_RUTA[ruta].catalogo == "zonas" and str(valor).strip().lower() not in zonas:
            raise HTTPException(status_code=422, detail={"errores": {ruta: "esa localidad no está entre las cargadas"}})
    await cat._backup_before_overwrite("config", actual)
    await cat._save_to_db("config", nuevo)
    cat.invalidar_caches_de_config()
    return {"ok": True, "guardados": sorted(limpios)}  # los derivados no se listan: se recalculan solos
