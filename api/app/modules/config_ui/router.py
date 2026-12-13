"""`/api/config/campos`: los campos editables de Configuración, declarados en `campos.py`.

GET  → secciones + campos con su valor vigente (config viva, o el default si la clave no está).
PATCH → guarda SOLO las rutas que llegan, validadas contra el esquema, sobre la config actual de la base.
        No pisa nada más (a diferencia del PUT del bloque entero) y deja un backup antes de escribir.
"""
from __future__ import annotations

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


def _poner(config: dict, ruta: str, valor: object) -> None:
    *padres, hoja = ruta.split(".")
    nodo = config
    for k in padres:
        if not isinstance(nodo.get(k), dict):
            nodo[k] = {}
        nodo = nodo[k]
    nodo[hoja] = valor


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
    if errores:
        raise HTTPException(status_code=422, detail={"errores": errores})

    # Se importa acá para evitar ciclos (catalog.router importa agent.tools).
    from app.modules.catalog import router as cat

    actual = await cat._load_from_db("config")
    if not isinstance(actual, dict):
        raise HTTPException(status_code=500, detail="No se pudo leer la configuración actual")
    await cat._backup_before_overwrite("config", actual)
    nuevo = dict(actual)
    for ruta, valor in limpios.items():
        _poner(nuevo, ruta, valor)
        for destino, f in DERIVADOS.get(ruta, []):
            _poner(nuevo, destino, f(valor))
    await cat._save_to_db("config", nuevo)
    cat.invalidar_caches_de_config()
    return {"ok": True, "guardados": sorted(limpios)}  # los derivados no se listan: se recalculan solos
