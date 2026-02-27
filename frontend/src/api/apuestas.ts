// src/api/apuestas.ts
import apiClient from "../lib/apiClient";
import {
  ApuestaCreate,
  ApuestaResponse,
  ApuestaHistorialResponse,
  ApuestasRecomendadasCategorizadas,
  EstadoApuesta,
} from "../types";

export interface ApuestasHistorialFilters {
  page?: number;
  page_size?: number;
  usuario_id?: number;
  estado?: EstadoApuesta; // "pendiente" | "ganada" | "perdida" | "anulada"
  fecha_desde?: string;
  fecha_hasta?: string;
  partido_id?: number;
}

export interface RecomendacionesFilters {
  cantidad?: number;
  min_probabilidad?: number; // 0.0 - 1.0
}

/**
 * Cliente API para endpoints de /apuestas
 */
export const apuestasApi = {
  /**
   * Crea una nueva apuesta.
   * Mapea a: POST /apuestas
   */
  create: async (
    payload: ApuestaCreate
  ): Promise<ApuestaResponse> => {
    const { data } = await apiClient.post<ApuestaResponse>(
      "/apuestas",
      payload
    );
    return data;
  },

  /**
   * Historial de apuestas con paginación y filtros.
   * Mapea a: GET /apuestas/historial
   */
  getHistorial: async (
    filters: ApuestasHistorialFilters = {}
  ): Promise<ApuestaHistorialResponse> => {
    const {
      page = 1,
      page_size = 20,
      usuario_id,
      estado,
      fecha_desde,
      fecha_hasta,
      partido_id,
    } = filters;

    const params: Record<string, unknown> = {
      page,
      page_size,
    };

    if (usuario_id != null) params.usuario_id = usuario_id;
    if (estado) params.estado = estado;
    if (fecha_desde) params.fecha_desde = fecha_desde;
    if (fecha_hasta) params.fecha_hasta = fecha_hasta;
    if (partido_id != null) params.partido_id = partido_id;

    const { data } =
      await apiClient.get<ApuestaHistorialResponse>(
        "/apuestas/historial",
        { params }
      );

    return data;
  },

  /**
   * Recomendaciones de apuestas clasificadas por perfil de riesgo.
   * Mapea a: GET /apuestas/recomendar/categorizadas
   */
  getRecomendadasCategorizadas: async (
    filters: RecomendacionesFilters = {}
  ): Promise<ApuestasRecomendadasCategorizadas> => {
    const { cantidad, min_probabilidad } = filters;

    const params: Record<string, unknown> = {};
    if (cantidad != null) params.cantidad = cantidad;
    if (min_probabilidad != null) {
      params.min_probabilidad = min_probabilidad;
    }

    const { data } =
      await apiClient.get<ApuestasRecomendadasCategorizadas>(
        "/apuestas/recomendar/categorizadas",
        { params }
      );
    return data;
  },
};
