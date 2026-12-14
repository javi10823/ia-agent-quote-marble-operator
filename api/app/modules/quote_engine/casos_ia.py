"""Servicio de casos de la IA: guarda cada presupuesto verificado como un «caso» (fila en `casos_ia` + planos en el volumen).

- `registrar_caso(db, quote_id)`: upsert idempotente; copia los planos a `OUTPUT_DIR/_casos/<id>/` solo si cambiaron
  y solo si queda espacio (`datos_ia.min_libre_mb`).
- `registrar_caso_en_sesion_propia(quote_id)`: igual, con su propia sesión, para llamarlo después del commit del
  que genera el PDF sin ensuciar su transacción. Puede lanzar: quien la llama lo envuelve en try/except (el PDF
  nunca depende de esto).
- `barrer_casos(...)`: registra los presupuestos validated/sent que no tienen caso o lo tienen más viejo.
- `borrar_caso(db, quote_id)`: lo que se hace al borrar el presupuesto.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import company_config
from app.core.config import settings
from app.models.caso_ia import CasoIA
from app.models.usage import TokenUsage
from app.models.quote import Quote, QuoteStatus
from app.modules.quote_engine import caso_ia as constructor

logger = logging.getLogger(__name__)

BARRIDO_LIMITE_ARRANQUE = 50


def _output_dir() -> Path:
    from app.core import static
    return Path(static.OUTPUT_DIR)


def carpeta_casos(quote_id: str) -> Path:
    return _output_dir() / "_casos" / quote_id


def _libre_mb(ruta: Path) -> float:
    """Espacio libre (MB) del volumen donde viven los planos."""
    base = ruta
    while not base.exists() and base != base.parent:
        base = base.parent
    return shutil.disk_usage(base).free / (1024 * 1024)


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloque)
    return h.hexdigest()


def _origen_plano(quote_id: str, nombre: str) -> Path | None:
    for base in (_output_dir(), Path("/tmp/output")):
        p = base / quote_id / "sources" / nombre
        if p.is_file():
            return p
    return None


def _nombre_seguro(nombre: str) -> str | None:
    n = os.path.basename(str(nombre))
    return n if n and n not in (".", "..") else None


def _copiar_planos(quote_id: str, archivos: list[dict]) -> None:
    """Completa `sha256`, `ruta` y `copiado` de cada archivo. Copia solo si el contenido cambió y hay espacio."""
    destino = carpeta_casos(quote_id)
    minimo = company_config.datos_ia_min_libre_mb()
    for a in archivos:
        nombre = _nombre_seguro(a["nombre"])
        origen = _origen_plano(quote_id, nombre) if nombre else None
        if not origen:
            continue
        a["sha256"] = _sha256(origen)
        copia = destino / nombre
        if copia.is_file() and _sha256(copia) == a["sha256"]:
            a["ruta"], a["copiado"] = f"_casos/{quote_id}/{nombre}", True
            continue
        if _libre_mb(destino) < minimo:
            logger.warning(f"[casos_ia] poco espacio libre: no se copia {nombre} del caso {quote_id}")
            continue
        try:
            destino.mkdir(parents=True, exist_ok=True)
            tmp = destino / f".{nombre}.{os.getpid()}.tmp"   # con varios workers: se copia aparte y se renombra
            shutil.copyfile(origen, tmp)
            os.replace(tmp, copia)
            a["ruta"], a["copiado"] = f"_casos/{quote_id}/{nombre}", True
        except OSError as e:
            logger.warning(f"[casos_ia] no se pudo copiar {nombre} del caso {quote_id}: {e}")


async def _leer_contexto(db: AsyncSession, quote_id: str):
    from app.modules.observability.models import AuditEvent

    usos = (await db.execute(select(TokenUsage).where(TokenUsage.quote_id == quote_id))).scalars().all()
    eventos = (await db.execute(
        select(AuditEvent.event_type, AuditEvent.created_at).where(
            AuditEvent.quote_id == quote_id,
            AuditEvent.event_type.in_(("quote.created", "quote.context_confirmed", "docs.generated")),
        )
    )).all()
    return usos, [{"event_type": t, "created_at": c} for t, c in eventos]


async def registrar_caso(db: AsyncSession, quote_id: str) -> CasoIA | None:
    """Crea o actualiza el caso del presupuesto. Devuelve None si el presupuesto no existe."""
    quote = (await db.execute(select(Quote).where(Quote.id == quote_id))).scalar_one_or_none()
    if quote is None:
        return None
    usos, eventos = await _leer_contexto(db, quote_id)

    datos = constructor.construir_datos(
        quote,
        usos=usos,
        eventos=eventos,
        modelos={"planos": settings.PLANOS_MODEL, "agente": settings.ANTHROPIC_MODEL},
        version_app=os.environ.get("RAILWAY_GIT_COMMIT_SHA") or None,
    )
    _copiar_planos(quote_id, datos["archivos"])
    estado = constructor.estado_del_caso(datos["lectura_ia"], datos["despiece_final"])
    ahora = datetime.now(timezone.utc)

    for _ in range(2):
        caso = (await db.execute(select(CasoIA).where(CasoIA.quote_id == quote_id))).scalar_one_or_none()
        if caso is None:
            caso = CasoIA(quote_id=quote_id, creado=ahora, actualizado=ahora,
                          version_esquema=constructor.VERSION_ESQUEMA, estado=estado, datos=datos)
            db.add(caso)
        else:
            caso.datos, caso.estado, caso.actualizado = datos, estado, ahora
            caso.version_esquema = constructor.VERSION_ESQUEMA
        try:
            await db.commit()
            return caso
        except IntegrityError:
            # Otro worker lo creó en el mismo instante: se reintenta como actualización.
            await db.rollback()
    return None


async def registrar_caso_en_sesion_propia(quote_id: str) -> CasoIA | None:
    from app.core import database
    async with database.AsyncSessionLocal() as sesion:
        return await registrar_caso(sesion, quote_id)


async def borrar_caso(db: AsyncSession, quote_id: str) -> None:
    """Borra la fila del caso (sin commit) y su carpeta de planos."""
    await db.execute(delete(CasoIA).where(CasoIA.quote_id == quote_id))
    try:
        shutil.rmtree(carpeta_casos(quote_id), ignore_errors=True)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[casos_ia] no se pudo borrar la carpeta del caso {quote_id}: {e}")


async def barrer_casos(limite: int = BARRIDO_LIMITE_ARRANQUE) -> dict:
    """Registra hasta `limite` presupuestos validated/sent sin caso, o con un caso más viejo que su última edición.

    Seguro con varios workers a la vez: la clave primaria evita duplicados. Cada presupuesto va en su propia
    sesión y un error en uno no frena a los demás.
    """
    from app.core import database

    async with database.AsyncSessionLocal() as sesion:
        filas = (await sesion.execute(
            select(Quote.id)
            .outerjoin(CasoIA, CasoIA.quote_id == Quote.id)
            .where(
                Quote.status.in_([QuoteStatus.VALIDATED, QuoteStatus.SENT]),
                (CasoIA.quote_id.is_(None)) | (CasoIA.actualizado < Quote.updated_at),
            )
            .order_by(Quote.updated_at.desc())
            .limit(max(1, int(limite)))
        )).all()
    ids = [r[0] for r in filas]
    registrados = errores = 0
    for qid in ids:
        try:
            if await registrar_caso_en_sesion_propia(qid):
                registrados += 1
        except Exception as e:  # noqa: BLE001 — un presupuesto raro no frena el barrido
            errores += 1
            logger.warning(f"[casos_ia] el barrido no pudo registrar {qid}: {type(e).__name__}: {e}")
    return {"revisados": len(ids), "registrados": registrados, "errores": errores}
