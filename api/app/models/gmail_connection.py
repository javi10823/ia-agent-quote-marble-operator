from datetime import datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class GmailConnection(Base):
    """Casilla de Gmail conectada (una sola por instalación: id = "default").
    El refresh token se guarda cifrado; nunca se devuelve por la API."""

    __tablename__ = "gmail_connections"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    connected_by: Mapped[str] = mapped_column(String(320), nullable=False)
    refresh_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    scopes: Mapped[str] = mapped_column(Text, default="")
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
