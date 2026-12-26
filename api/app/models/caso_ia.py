from datetime import datetime
from sqlalchemy import String, Integer, DateTime, JSON
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.core.database import Base


class CasoIA(Base):
    """Un presupuesto verificado, guardado como «caso» para medir (y algún día entrenar o comparar) modelos.

    Una fila por presupuesto. `datos` tiene la forma que arma `quote_engine.caso_ia.construir_datos`.
    Se borra junto con el presupuesto.
    """
    __tablename__ = "casos_ia"

    quote_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version_esquema: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # 'verificado' (hay lectura de la IA y despiece final) o 'parcial'
    estado: Mapped[str] = mapped_column(String(20), default="parcial")
    datos: Mapped[dict] = mapped_column(JSON, default=dict)
