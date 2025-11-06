# backend/schemas.py
import re
from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field, field_validator

# ===============================
# MODELOS DE PARTIDOS
# ===============================

class PartidoBase(BaseModel):
    equipo_local: str = Field(..., example="River Plate")
    equipo_visitante: str = Field(..., example="Boca Juniors")
    liga: Optional[str] = Field(None, example="Liga Profesional")
    fecha: Optional[datetime] = None

# ===============================
# CREACIÓN DE PARTIDO (entrada POST)
# ===============================

class PartidoCreate(PartidoBase):
    match_id: Optional[str] = None
    stats_local: Optional[dict] = None
    stats_visitante: Optional[dict] = None


class PartidoAnalisisRequest(PartidoBase):
    usar_api: Optional[bool] = Field(default=False)
    api_tipo: Optional[str] = Field(default="football_data")
    iteraciones: Optional[int] = Field(default=5000)
    bankroll: Optional[float] = Field(default=1000.0)
    stats_local: Optional[dict] = None
    stats_visitante: Optional[dict] = None


class PartidoPrediccion(BaseModel):
    win_prob_local: float
    draw_prob: float
    win_prob_visitante: float


class PartidoStats(BaseModel):
    goles_promedio: float
    goles_contra_promedio: float
    posesion: float
    win_rate: float
    tiros_promedio: float
    form_factor: float


class PartidoAnalisisResponse(BaseModel):
    equipo_local: str
    equipo_visitante: str
    prediccion: PartidoPrediccion
    confianza: float
    stats_local: PartidoStats
    stats_visitante: PartidoStats
    kelly: Any
    timestamp: datetime

    class Config:
        from_attributes = True  # ORM compatible
# ===============================
# RESPUESTA DE PARTIDO (para listados e historial)
# ===============================

class PartidoResponse(PartidoBase):
    id: int
    match_id: Optional[str] = None
    fecha: Optional[datetime] = None
    stats_local: Optional[dict] = None
    stats_visitante: Optional[dict] = None

    class Config:
        from_attributes = True


# ===============================
# MODELOS DE USUARIO
# ===============================

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UsuarioBase(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        if not EMAIL_REGEX.match(value):
            raise ValueError("Formato de email inválido")
        return value


class UsuarioCreate(UsuarioBase):
    password: str


class UsuarioLogin(UsuarioBase):
    password: str


class UsuarioResponse(UsuarioBase):
    id: int
    is_active: bool

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ===============================
# MODELOS DE APUESTA
# ===============================

class ApuestaBase(BaseModel):
    partido_id: int
    tipo: str
    monto: float


class ApuestaResponse(ApuestaBase):
    id: int
    usuario_id: int
    estado: Optional[str] = "pendiente"

    class Config:
        from_attributes = True


# ===============================
# MODELO DE LOG
# ===============================

class LogItem(BaseModel):
    level: str
    message: str
    timestamp: str


class KellyInfo(BaseModel):
    apuesta_sugerida: Optional[float] = None
    amount: Optional[float] = None
    ev: Optional[float] = None
    recomendacion: Optional[str] = None


class PartidoDetalle(BaseModel):
    liga: Optional[str] = None
    fecha_partido: Optional[datetime] = None
    estadisticas: Optional[dict] = None


class AnalisisDetalle(BaseModel):
    id: int
    partido_id: Optional[int] = None
    equipo_local: str
    equipo_visitante: str
    fecha_analisis: datetime
    probabilidad_local: float
    probabilidad_empate: float
    probabilidad_visitante: float
    confianza: float
    kelly_stake: Optional[float] = None
    recomendacion: Optional[str] = None
    partido_detalles: Optional[PartidoDetalle] = None

    class Config:
        from_attributes = True
