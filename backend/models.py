# backend/models.py
from sqlalchemy import Column, Integer, String, Text, DateTime, Float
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
