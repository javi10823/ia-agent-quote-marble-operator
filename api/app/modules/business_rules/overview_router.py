"""`GET /api/reglas-de-negocio` · reglas vigentes en lenguaje de operador (solo lectura, con sesión)."""
from fastapi import APIRouter

from app.modules.business_rules.overview import build_overview

router = APIRouter(tags=["business-rules"])


@router.get("/reglas-de-negocio", summary="Reglas de negocio vigentes para mostrar en Configuración")
async def reglas_de_negocio() -> dict:
    return build_overview()
