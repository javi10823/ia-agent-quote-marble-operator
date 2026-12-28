import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.core.config import settings

_engine_kwargs = {
    "echo": settings.APP_ENV == "development",
    "pool_pre_ping": True,
}
# Pool config only for PostgreSQL (SQLite doesn't support it)
if "sqlite" not in settings.DATABASE_URL:
    _engine_kwargs.update(pool_size=5, max_overflow=10, pool_timeout=30, pool_recycle=600)

engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def init_db():
    async with engine.begin() as conn:
        # noqa - ensures models are registered in Base.metadata before create_all
        from app.models import quote, user, plan_topology_cache, gmail_connection, gmail_message, caso_ia  # noqa: F401
        from app.modules.observability import models as _audit_models  # noqa: F401
        from app.modules.observability import system_config as _sysconfig_models  # noqa: F401
        await conn.run_sync(Base.metadata.create_all)

        # Migrations only needed for PostgreSQL (existing deploys)
        # SQLite creates tables fresh via create_all above
        if "sqlite" in settings.DATABASE_URL:
            return

        # Migrate: expand varchar columns + add parent_quote_id
        await conn.execute(
            __import__("sqlalchemy").text(
                "ALTER TABLE quotes "
                "ALTER COLUMN client_name TYPE VARCHAR(500), "
                "ALTER COLUMN project TYPE VARCHAR(500), "
                "ALTER COLUMN material TYPE VARCHAR(500)"
            )
        )
        for col_sql in [
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS parent_quote_id VARCHAR",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS source VARCHAR(20) DEFAULT 'operator'",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS drive_file_id VARCHAR(200)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS quote_breakdown JSON",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS source_files JSON",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1 NOT NULL",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS notes TEXT",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS client_phone VARCHAR(100)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS client_email VARCHAR(200)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS localidad VARCHAR(200)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS colocacion BOOLEAN DEFAULT FALSE",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS pileta VARCHAR(50)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS anafe BOOLEAN DEFAULT FALSE",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS pieces JSON",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS conversation_id VARCHAR(100)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS change_history JSON DEFAULT '[]'",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS sink_type JSON",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS is_building BOOLEAN DEFAULT FALSE",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS quote_kind VARCHAR(30) DEFAULT 'standard'",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS comparison_group_id VARCHAR(200)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS drive_pdf_url VARCHAR(500)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS drive_excel_url VARCHAR(500)",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS resumen_obra JSON",
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS email_draft JSON",
            # PR #24 — Condiciones de Contratación PDF para edificios.
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS condiciones_pdf JSON",
            # PR #400 — Snapshot raw del body POST /api/v1/quote para quotes
            # source="web". Permite auditar el caso Fabiana y similares
            # (qué mandó el bot vs qué derivó el backend). NULL para quotes
            # web pre-#400 (no hay backfill posible — el body original se perdió).
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS web_input JSON",
            # Vigía: marca «Revisar» liviana para la lista (n avisos + primeros textos).
            "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS vigia JSON",
            # PR #19 — backfill is_building para quotes que tenían is_edificio=true
            # solo en el JSON breakdown. Idempotente (UPDATE WHERE).
            "UPDATE quotes SET is_building = TRUE "
            "WHERE (is_building IS NULL OR is_building = FALSE) "
            "AND quote_breakdown IS NOT NULL "
            "AND (quote_breakdown->>'is_edificio')::text = 'true'",
        ]:
            try:
                await conn.execute(__import__("sqlalchemy").text(col_sql))
            except Exception as e:
                err_lower = str(e).lower()
                if "already exists" in err_lower or "duplicate" in err_lower:
                    pass  # Idempotent — column already exists
                else:
                    logging.error(f"Migration FAILED: {col_sql[:60]}... → {e}")
                    raise

        # Create token_usage table for API cost tracking
        await conn.execute(
            __import__("sqlalchemy").text("""
                CREATE TABLE IF NOT EXISTS token_usage (
                    id SERIAL PRIMARY KEY,
                    quote_id VARCHAR(200),
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    input_tokens INTEGER DEFAULT 0,
                    output_tokens INTEGER DEFAULT 0,
                    cache_read_tokens INTEGER DEFAULT 0,
                    cache_write_tokens INTEGER DEFAULT 0,
                    model VARCHAR(50) DEFAULT 'sonnet',
                    cost_usd FLOAT DEFAULT 0.0,
                    iterations INTEGER DEFAULT 1
                )
            """)
        )
        # De dónde viene cada llamada a la IA. Solo 'agente' (o NULL, filas viejas) cuenta para el tope mensual.
        await conn.execute(
            __import__("sqlalchemy").text(
                "ALTER TABLE token_usage ADD COLUMN IF NOT EXISTS origen VARCHAR(40) DEFAULT 'agente'"
            )
        )

        for _col in ("etapa VARCHAR(40)", "duracion_ms INTEGER", "fallo VARCHAR(40)"):
            await conn.execute(
                __import__("sqlalchemy").text(f"ALTER TABLE token_usage ADD COLUMN IF NOT EXISTS {_col}")
            )

        # Casos de la IA: un presupuesto verificado por fila (datos en JSON; los planos van en el volumen)
        await conn.execute(
            __import__("sqlalchemy").text("""
                CREATE TABLE IF NOT EXISTS casos_ia (
                    quote_id VARCHAR(200) PRIMARY KEY,
                    creado TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    actualizado TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    version_esquema INTEGER DEFAULT 1,
                    estado VARCHAR(20) DEFAULT 'parcial',
                    datos JSON
                )
            """)
        )

        # Create catalogs table for persistent catalog storage
        await conn.execute(
            __import__("sqlalchemy").text("""
                CREATE TABLE IF NOT EXISTS catalogs (
                    name VARCHAR(100) PRIMARY KEY,
                    content JSON NOT NULL,
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """)
        )

        # Create catalog_backups table for import safety
        await conn.execute(
            __import__("sqlalchemy").text("""
                CREATE TABLE IF NOT EXISTS catalog_backups (
                    id SERIAL PRIMARY KEY,
                    catalog_name VARCHAR(100) NOT NULL,
                    content JSON NOT NULL,
                    source_file VARCHAR(500),
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    stats JSON
                )
            """)
        )

        # ──────────────────────────────────────────────────────────────
        # PR — Observability: audit_events + índices
        # ──────────────────────────────────────────────────────────────
        # ⚠️ Schema changes require careful migration.
        # `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` is supported on
        # Postgres ≥ 9.6, but if you ever need to rename, drop, or
        # change a column type, **don't do it inline here** — open a
        # dedicated PR with a tested upgrade path (and consider
        # introducing alembic for that). The init_db() pattern is
        # acceptable for additive changes only. See diagnostic §F10.
        await conn.execute(
            __import__("sqlalchemy").text("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    id VARCHAR(64) PRIMARY KEY,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    event_type VARCHAR(64) NOT NULL,
                    source VARCHAR(32) NOT NULL,
                    quote_id VARCHAR(64),
                    session_id VARCHAR(64),
                    actor VARCHAR(120) NOT NULL,
                    actor_kind VARCHAR(20) NOT NULL,
                    request_id VARCHAR(64),
                    turn_index INTEGER,
                    summary TEXT NOT NULL,
                    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                    payload_truncated BOOLEAN NOT NULL DEFAULT FALSE,
                    success BOOLEAN NOT NULL DEFAULT TRUE,
                    error_message TEXT,
                    elapsed_ms INTEGER
                )
            """)
        )
        for idx_sql in [
            "CREATE INDEX IF NOT EXISTS idx_audit_quote_created ON audit_events (quote_id, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_audit_event_created ON audit_events (event_type, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_audit_actor_created ON audit_events (actor, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_audit_request_created ON audit_events (request_id, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events (created_at DESC)",
        ]:
            try:
                await conn.execute(__import__("sqlalchemy").text(idx_sql))
            except Exception as e:
                err_lower = str(e).lower()
                if "already exists" in err_lower or "duplicate" in err_lower:
                    pass
                else:
                    logging.warning(f"audit index FAILED: {idx_sql[:60]}... → {e}")

        # PR — Phase 2 (global debug mode): columna debug_payload en
        # audit_events para distinguir events capturados con global_debug=ON.
        # ⚠️ Mismo aviso del comentario anterior: ALTER TABLE ADD COLUMN IF
        # NOT EXISTS está OK para columnas aditivas. Cambios destructivos
        # van en PR dedicado con upgrade path testeado.
        try:
            await conn.execute(
                __import__("sqlalchemy").text(
                    "ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS "
                    "debug_payload BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
        except Exception as e:
            err_lower = str(e).lower()
            if "already exists" not in err_lower and "duplicate" not in err_lower:
                logging.warning(f"audit_events.debug_payload migration FAILED: {e}")

        # Add 'pending' value to quotestatus enum if not present
        try:
            await conn.execute(
                __import__("sqlalchemy").text(
                    "ALTER TYPE quotestatus ADD VALUE IF NOT EXISTS 'PENDING'"
                )
            )
        except Exception as e:
            if "already exists" not in str(e).lower() and "duplicate" not in str(e).lower():
                logging.error(f"Migration FAILED: add PENDING to quotestatus → {e}")


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def cleanup_empty_drafts():
    """Delete draft quotes that are truly abandoned placeholders.

    "Abandoned" means: inactive for >1h AND nothing real attached —
    no client_name, no plano adjunto, no historial de chat. Un quote
    con cualquiera de esos es trabajo en curso y NO se toca.

    Causa raíz del bug que arregla esta función (ver regresión en
    tests/test_cleanup_drafts.py): antes borrábamos cualquier draft con
    `material IS NULL` más de 1h de antigüedad. Pero `material` se setea
    recién en Paso 2 (tras confirmar el despiece), así que durante todo
    el Paso 1 — brief, plano, Dual Read, revisar medidas — material
    queda NULL. Si el operador tardaba >1h (esperar a Opus, corregir,
    revisar con cliente) y otro tab disparaba `POST /quotes` (que lanza
    cleanup fire-and-forget), o Railway hacía cold-start, el quote se
    borraba en pleno flow y `[DUAL_READ_CONFIRMED]` volvía 404 → el
    frontend redirigía al listado perdiendo todo el trabajo.

    Fix:
    - Usar `updated_at` en vez de `created_at` — actividad reciente
      preserva la quote aunque sea vieja.
    - Sacar el check de `material IS NULL` — material null es estado
      normal en Paso 1.
    - Preservar cualquier quote con source_files (plano pegado) o con
      mensajes en el historial.
    """
    if settings.APP_ENV == "test":
        return  # Skip cleanup in test environment

    await _cleanup_empty_drafts_impl()


async def _cleanup_empty_drafts_impl():
    """Implementation sin el guard de APP_ENV=test para poder testear."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import delete, cast, String
    from app.models.quote import Quote

    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            delete(Quote).where(
                Quote.status == "draft",
                # "Idle for >1h" — updated_at refleja la última edición,
                # not created_at. Un quote activo se actualiza en cada turno
                # de chat (messages, quote_breakdown, source_files), así que
                # nunca llega al cutoff mientras el operador esté laburando.
                Quote.updated_at < cutoff,
                # Empty placeholder: sin cliente asignado.
                (Quote.client_name == "") | (Quote.client_name.is_(None)),
                # Nunca borrar si hay plano adjunto (es trabajo real).
                # source_files arranca como NULL; al subir el primer plano
                # pasa a una lista con 1+ items.
                (Quote.source_files.is_(None)) | (cast(Quote.source_files, String).in_(("null", "[]"))),
                # Nunca borrar si hay historial de chat.
                # messages arranca como [] (default=list), pasa a >1 item
                # apenas Valentina responde.
                cast(Quote.messages, String).in_(("null", "[]")),
                # Never delete web-originated quotes — they may be in progress
                (Quote.source != "web") | (Quote.source.is_(None)),
            )
        )
        if result.rowcount > 0:
            await db.commit()
            logging.info(f"Cleaned up {result.rowcount} empty draft(s)")
        else:
            await db.commit()
