# backend/schemas.py
from pydantic import BaseModel, EmailStr, Field, ConfigDict
from datetime import datetime
from typing import Optional, Any, List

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


class AnalisisDetalle(BaseModel):
    id: int
    partido_id: Optional[int] = None
    probabilidad_local: Optional[float] = None
    probabilidad_empate: Optional[float] = None
    probabilidad_visitante: Optional[float] = None
    recomendacion: Optional[str] = None
    kelly_stake: Optional[float] = None
    created_at: Optional[datetime] = None
    resultado_predicho: Optional[str] = None
    probabilidades: Optional[dict] = None
    cuotas: Optional[dict] = None
    modelo_usado: Optional[str] = None
    fecha_analisis: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

    class Config:
        orm_mode = True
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

class UsuarioBase(BaseModel):
    email: EmailStr


class UsuarioCreate(UsuarioBase):
    password: str


class UsuarioLogin(BaseModel):
    email: EmailStr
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
