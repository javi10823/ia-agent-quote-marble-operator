from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class GmailMessage(Base):
    """Mail de la casilla conectada ya revisado. La clave es el id del mensaje de Gmail:
    así un mail no se clasifica ni se lista dos veces. No se guarda el cuerpo del mail."""

    __tablename__ = "gmail_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # id de mensaje de Gmail
    thread_id: Mapped[str] = mapped_column(String(64), default="")
    from_name: Mapped[str] = mapped_column(String(200), default="")
    from_email: Mapped[str] = mapped_column(String(320), default="")
    subject: Mapped[str] = mapped_column(String(500), default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snippet: Mapped[str] = mapped_column(Text, default="")
    attachments: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{filename,mime,size}]
    es_pedido: Mapped[bool] = mapped_column(default=False)
    resumen: Mapped[str] = mapped_column(String(300), default="")
    # nuevo | descartado | presupuesto (el paso 3 lo marca al crear el presupuesto)
    status: Mapped[str] = mapped_column(String(20), default="nuevo")
    quote_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
