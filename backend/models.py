# backend/models.py
from sqlalchemy import Column, Integer, String, Text, DateTime, Float, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from .database import Base
import json

class Partido(Base):
    __tablename__ = "partidos"
    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(String, unique=True, index=True)
    equipo_local = Column(String)
    equipo_visitante = Column(String)
    fecha = Column(DateTime)
    liga = Column(String)
    stats_local = Column(Text)
    stats_visitante = Column(Text)

    analisis = relationship(
        "Analisis",
        back_populates="partido",
        cascade="all, delete-orphan",
    )

    def to_dict(self):
        return {
            "id": self.id,
            "match_id": self.match_id,
            "equipo_local": self.equipo_local,
            "equipo_visitante": self.equipo_visitante,
            "fecha": self.fecha.isoformat(),
            "liga": self.liga,
            "stats_local": json.loads(self.stats_local) if self.stats_local else {},
            "stats_visitante": json.loads(self.stats_visitante) if self.stats_visitante else {}
        }

class Usuario(Base):
    __tablename__ = "usuarios"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    is_active = Column(Integer, default=1)

class Apuesta(Base):
    __tablename__ = "apuestas"
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer)
    partido_id = Column(Integer)
    monto = Column(Float)
    tipo = Column(String)
    estado = Column(String)


class Analisis(Base):
    __tablename__ = "analisis"

    id = Column(Integer, primary_key=True, index=True)
    partido_id = Column(Integer, ForeignKey("partidos.id"), index=True)
    probabilidad_local = Column(Float, nullable=True)
    probabilidad_empate = Column(Float, nullable=True)
    probabilidad_visitante = Column(Float, nullable=True)
    recomendacion = Column(String, nullable=True)
    kelly_stake = Column(Float, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)

    partido = relationship("Partido", back_populates="analisis")
