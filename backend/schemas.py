# backend/schemas.py
import re
from datetime import datetime
from typing import Any, List, Optional, Dict
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ===============================
# MODELOS DE PARTIDOS
# ===============================

class PartidoBase(BaseModel):
    equipo_local: str = Field(..., json_schema_extra={"examples": ["River Plate"]})
    equipo_visitante: str = Field(..., json_schema_extra={"examples": ["Boca Juniors"]})
    liga: Optional[str] = Field(None, json_schema_extra={"examples": ["Liga Profesional"]})
    fecha: Optional[datetime] = None

# ===============================
# CREACIÓN DE PARTIDO (entrada POST)
# ===============================

class PartidoCreate(PartidoBase):
    match_id: Optional[str] = None
    stats_local: Optional[Dict[str, Any]] = None
    stats_visitante: Optional[Dict[str, Any]] = None


class PartidoAnalisisRequest(PartidoBase):
    stats_local: Optional[Dict[str, Any]] = None
    stats_visitante: Optional[Dict[str, Any]] = None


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

class KellyInfo(BaseModel):
    apuesta_sugerida: Optional[float] = None
    amount: Optional[float] = None
    ev: Optional[float] = None
    recomendacion: Optional[str] = None

class PartidoAnalisisResponse(BaseModel):
    equipo_local: str
    equipo_visitante: str
    prediccion: PartidoPrediccion
    confianza: float
    stats_local: Optional[Dict[str, Any]] = None
    stats_visitante: Optional[Dict[str, Any]] = None
    kelly: KellyInfo
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)
# ===============================
# RESPUESTA DE PARTIDO (para listados e historial)
# ===============================

class PartidoResponse(PartidoBase):
    id: int
    match_id: Optional[str] = None
    stats_local: Optional[Dict[str, Any]] = None
    stats_visitante: Optional[Dict[str, Any]] = None
    kickoff_utc: Optional[str] = None
    operating_day_utc: Optional[str] = None
    provider_status: Optional[str] = None
    status_category: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ===============================
# MODELOS DE USUARIO
# ===============================

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UsuarioBase(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = str(value).strip().lower()
        if not EMAIL_REGEX.match(normalized):
            raise ValueError("Formato de email inválido")
        return normalized


class UsuarioCreate(UsuarioBase):
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 8:
            raise ValueError("La contraseña debe tener al menos 8 caracteres")
        return stripped


class UsuarioLogin(UsuarioBase):
    password: str


class UsuarioResponse(UsuarioBase):
    id: int
    is_active: bool

    model_config = ConfigDict(from_attributes=True)

class UsuarioOut(UsuarioBase):
    """
    Esquema de salida para mostrar los datos públicos del usuario
    (por ejemplo en /usuarios/me).
    """
    id: int
    is_active: bool = True  # opcional, útil si tu modelo lo usa

    model_config = ConfigDict(from_attributes=True)



class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ===============================
# MODELOS DE APUESTA
# ===============================
class EstadoApuesta(str, Enum):
    pendiente = "pendiente"
    ganada = "ganada"
    perdida = "perdida"
    anulada = "anulada"


class CategoriaApuesta(str, Enum):
    pro = "pro"
    valor = "valor"
    sonadora = "sonadora"


class NivelRiesgo(str, Enum):
    bajo = "bajo"
    medio = "medio"
    alto = "alto"


class ApuestaBase(BaseModel):
    partido_id: int
    tipo: str
    monto: float

class ApuestaCreate(ApuestaBase):
    """
    Esquema de entrada para crear una apuesta.
    usuario_id se obtiene del token autenticado (no del body).
    """
    pass

class ApuestaResponse(ApuestaBase):
    id: int
    usuario_id: int
    estado: EstadoApuesta = EstadoApuesta.pendiente

    model_config = ConfigDict(from_attributes=True)

class ApuestaUpdateEstado(BaseModel):
    estado: EstadoApuesta = Field(
        ...,
        description="Nuevo estado de la apuesta (pendiente, ganada, perdida, anulada)",
    )

class ApuestaRecomendada(BaseModel):
    id: int
    partido_id: Optional[int] = None
    partido: str
    mercado: str
    pick: str
    probabilidad: float
    cuota: float
    liga: Optional[str] = None
    origen: str = "simulado"

    categoria: Optional[CategoriaApuesta] = None  # "pro" | "valor" | "sonadora"
    riesgo: Optional[NivelRiesgo] = None          # "bajo" | "medio" | "alto"
    ev: Optional[float] = None                    # valor esperado (por unidad apostada)
    stake_sugerido: Optional[float] = None        # % de banca sugerido

    model_config = ConfigDict(from_attributes=True)

class ApuestasRecomendadasCategorizadas(BaseModel):
    """
    Respuesta agrupada por categoría de riesgo:
    - pro: apuestas núcleo de estrategia
    - valor: apuestas de valor con riesgo medio
    - sonadoras: cuotas altas / bug respaldadas por el modelo
    """
    pro: List[ApuestaRecomendada] = Field(default_factory=list)
    valor: List[ApuestaRecomendada] = Field(default_factory=list)
    sonadoras: List[ApuestaRecomendada] = Field(default_factory=list)

# ===============================
# MODELO DE LOG
# ===============================

class LogItem(BaseModel):
    level: str
    message: str
    timestamp: str

class PartidoDetalle(BaseModel):
    liga: Optional[str] = None
    fecha_partido: Optional[datetime] = None
    estadisticas: Optional[Dict[str, Any]] = None


class AnalisisDetalle(BaseModel):
    id: int
    partido_id: Optional[int] = None
    equipo_local: str
    equipo_visitante: str
    fecha_analisis: datetime
    probabilidad_local: Optional[float] = None
    probabilidad_empate: Optional[float] = None
    probabilidad_visitante: Optional[float] = None
    confianza: Optional[float] = None
    kelly_stake: Optional[float] = None
    recomendacion: Optional[str] = None
    partido_detalles: Optional[PartidoDetalle] = None

    model_config = ConfigDict(from_attributes=True)

# ===============================
# MODELOS DE SALIDA / HISTORIAL
# ===============================

class AnalisisItem(BaseModel):
    id: int
    fecha: datetime
    local: str
    visitante: str
    probabilidades: Dict[str, Any]
    confianza: Optional[float] = None
    kelly_stake: Optional[float] = None
    recomendacion: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class ApuestaHistorialResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_prev: bool
    apuestas: List[ApuestaResponse]

    model_config = ConfigDict(from_attributes=True)

class AnalisisHistorialResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_prev: bool
    analisis: List[AnalisisItem]

    model_config = ConfigDict(from_attributes=True)


class AnalisisExportResponse(BaseModel):
    total: int
    filtros: Dict[str, Any]
    analisis: List[AnalisisItem]

    model_config = ConfigDict(from_attributes=True)


class WarningReason(str, Enum):
    INCOMPLETE_MARKET_LINE = "incomplete market-line (no complete selection set)"


class ValueReportSource(str, Enum):
    API_FOOTBALL = "api_football"


class WarningItem(BaseModel):
    fixture_id: int
    market_id: int
    line: Optional[float] = None
    reason: WarningReason
    required_selection_count: int
    closing_selection_count: int
    non_closing_selection_count: int


class ValueReportItem(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    odds_snapshot_id: int
    fixture_id: int
    market_id: int
    line: Optional[float] = None
    selection_key: str
    provider_selection: str
    bookmaker_id: int
    captured_at_utc: str
    source: str
    is_closing: bool
    odds: float
    implied_prob: Optional[float] = None
    overround: Optional[float] = None
    devig_prob: Optional[float] = None
    model_prob: Optional[float] = None
    ev: Optional[float] = None
    decision: bool
    reason: str


class ValueReportResponse(BaseModel):
    fixture_id: int
    bookmaker_id: int
    source: ValueReportSource
    prefer_is_closing: bool
    chosen_is_closing: Optional[bool] = None
    as_of_captured_at_utc: Optional[str] = None
    min_prob: float
    count: int
    warnings: List[WarningItem] = Field(default_factory=list)
    items: List[ValueReportItem] = Field(default_factory=list)
