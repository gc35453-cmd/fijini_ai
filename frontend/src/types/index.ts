// Auth
export interface UsuarioOut {
  id: number;
  email: string;
  is_active: boolean;
}
export type Usuario = UsuarioOut;

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

// Partidos
export interface PartidoResponse {
  id: number;
  equipo_local: string;
  equipo_visitante: string;
  liga?: string;
  fecha?: string;
  kickoff_utc?: string | null;
  operating_day_utc?: string | null;
  provider_status?: string | null;
  status_category?: string | null;
  match_id?: string;
  stats_local?: Record<string, any>;
  stats_visitante?: Record<string, any>;
}

export interface PartidoCreate {
  equipo_local: string;
  equipo_visitante: string;
  liga?: string;
  fecha?: string;
  match_id?: string;
}

export interface PartidoAnalisisRequest {
  equipo_local: string;
  equipo_visitante: string;
  liga?: string;
  fecha?: string;
  usar_api?: boolean;
  iteraciones?: number;
  bankroll?: number;
  stats_local?: Record<string, any>;
  stats_visitante?: Record<string, any>;
}

export interface PartidoAnalisisResponse {
  equipo_local: string;
  equipo_visitante: string;
  prediccion: {
    win_prob_local: number;
    draw_prob: number;
    win_prob_visitante: number;
  };
  confianza: number;
  kelly: {
    apuesta_sugerida?: number;
    amount?: number;
    ev?: number;
    recomendacion?: string;
  };
  timestamp: string;
}

// Análisis
export interface AnalisisItem {
  id: number;
  fecha: string;
  local: string;
  visitante: string;
  probabilidades: Record<string, any>;
  confianza?: number;
  kelly_stake?: number;
  recomendacion?: string;
}

export interface AnalisisDetalle extends AnalisisItem {
  equipo_local: string;
  equipo_visitante: string;
  probabilidad_local?: number;
  probabilidad_empate?: number;
  probabilidad_visitante?: number;
  partido_detalles?: {
    liga?: string;
    fecha_partido?: string;
    estadisticas?: Record<string, any>;
  };
}

export interface AnalisisHistorialResponse {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
  analisis: AnalisisItem[];
}

// System
export interface SystemInfoResponse {
  sistema: string;
  version: string;
  estadisticas: {
    analisis_realizados: number;
    partidos_registrados: number;
    usuarios: number;
    guardrails_recomendaciones: Record<string, unknown>;
  };
  ultimo_analisis: { fecha: string; partido: string } | null;
}

export interface SystemHealthResponse {
  status: string;
  version: string;
  database: { status: string; info?: string };
  analysis?: { status: string; info?: string };
  ai_engine?: { status: string; info?: string };
  timestamp?: string;
}

export interface SystemTablesResponse {
  total_tablas: number;
  tablas: { table: string; registros: number | string }[];
}

// =====================
// Apuestas
// =====================

export type EstadoApuesta = "pendiente" | "ganada" | "perdida" | "anulada";

export interface ApuestaBase {
  partido_id: number;
  tipo: string;
  monto: number;
}

export interface ApuestaCreate extends ApuestaBase {}

export interface ApuestaResponse extends ApuestaBase {
  id: number;
  usuario_id: number;
  estado: EstadoApuesta;
}

export interface ApuestaRecomendada {
  id: number;
  partido_id?: number;
  partido: string;
  mercado: string;
  pick: string;
  probabilidad: number; // 0.0 - 1.0
  cuota: number;
  liga?: string;
  origen: string;

  // Campos calculados por el motor de apuestas
  categoria?: "pro" | "valor" | "sonadora";
  riesgo?: "bajo" | "medio" | "alto";
  ev?: number;               // valor esperado (por unidad apostada)
  stake_sugerido?: number;   // % de banca sugerido (1 = 1 %)
}

export interface ApuestaHistorialResponse {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
  apuestas: ApuestaResponse[];
}

export interface ApuestasRecomendadasCategorizadas {
  pro: ApuestaRecomendada[];
  valor: ApuestaRecomendada[];
  sonadoras: ApuestaRecomendada[];
}
