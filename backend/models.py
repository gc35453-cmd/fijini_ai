# backend/models.py
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from .database import Base
import json

class Partido(Base):
    __tablename__ = "partidos"

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(String, unique=True, index=True, nullable=True)
    equipo_local = Column(String, nullable=False)
    equipo_visitante = Column(String, nullable=False)
    fecha = Column(DateTime, nullable=True)
    liga = Column(String, nullable=True)
    stats_local = Column(Text, nullable=True)
    stats_visitante = Column(Text, nullable=True)

    analisis = relationship(
        "AnalisisIA",
        back_populates="partido",
        lazy="selectin",
    )

    @staticmethod
    def _loads(value: Optional[str]) -> Dict[str, Any]:
        if not value:
            return {}
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return {}

    @property
    def stats_local_dict(self) -> Dict[str, Any]:
        return self._loads(self.stats_local)

    @property
    def stats_visitante_dict(self) -> Dict[str, Any]:
        return self._loads(self.stats_visitante)

    @property
    def estadisticas(self) -> Dict[str, Any]:
        return {
            "stats_local": self.stats_local_dict,
            "stats_visitante": self.stats_visitante_dict,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "match_id": self.match_id,
            "equipo_local": self.equipo_local,
            "equipo_visitante": self.equipo_visitante,
            "fecha": self.fecha.isoformat() if self.fecha else None,
            "liga": self.liga,
            "stats_local": self.stats_local_dict,
            "stats_visitante": self.stats_visitante_dict,
        }

class Usuario(Base):
    __tablename__ = "usuarios"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    apuestas = relationship("Apuesta", back_populates="usuario", lazy="selectin")

class Apuesta(Base):    
    __tablename__ = "apuestas"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False)
    partido_id = Column(Integer, ForeignKey("partidos.id"), nullable=False)
    monto = Column(Float, nullable=False)
    tipo = Column(String, nullable=False)
    estado = Column(String, default="pendiente", nullable=False)

    usuario = relationship("Usuario", back_populates="apuestas", lazy="joined")
    partido = relationship("Partido", lazy="joined")


class AnalisisIA(Base):
    __tablename__ = "analisis"

    id = Column(Integer, primary_key=True, index=True)
    partido_id = Column(Integer, ForeignKey("partidos.id"), nullable=True)
    equipo_local = Column(String, nullable=False)
    equipo_visitante = Column(String, nullable=False)
    probabilidad_local = Column(Float, nullable=False)
    probabilidad_empate = Column(Float, nullable=False)
    probabilidad_visitante = Column(Float, nullable=False)
    confianza = Column(Float, nullable=False)
    kelly_stake = Column(Float, nullable=True)
    recomendacion = Column(String, nullable=True)
    stats_local = Column(Text, nullable=True)
    stats_visitante = Column(Text, nullable=True)
    kelly_json = Column(Text, nullable=True)
    fecha_analisis = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    partido = relationship("Partido", back_populates="analisis", lazy="joined")

    @property
    def stats_local_dict(self) -> Dict[str, Any]:
        return Partido._loads(self.stats_local)

    @property
    def stats_visitante_dict(self) -> Dict[str, Any]:
        return Partido._loads(self.stats_visitante)

    @property
    def kelly_dict(self) -> Dict[str, Any]:
        if not self.kelly_json:
            return {}
        try:
            return json.loads(self.kelly_json)
        except (TypeError, ValueError):
            return {}
