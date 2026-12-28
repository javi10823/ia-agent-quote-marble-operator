from datetime import datetime
from sqlalchemy import String, Float, Integer, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.core.database import Base


class TokenUsage(Base):
    __tablename__ = "token_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quote_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)
    model: Mapped[str] = mapped_column(String(50), default="sonnet")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    iterations: Mapped[int] = mapped_column(Integer, default=1)
    # De dónde viene la llamada: "agente" (ciclo del chat, lo único que cuenta para el tope mensual) u otro
    origen: Mapped[str | None] = mapped_column(String(40), nullable=True, default="agente", server_default="agente")
    # Paso de la lectura de un plano, cuánto tardó la llamada y por qué falló (None = salió bien)
    etapa: Mapped[str | None] = mapped_column(String(40), nullable=True)
    duracion_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fallo: Mapped[str | None] = mapped_column(String(40), nullable=True)
