// src/api/partidos.ts
import apiClient from "../lib/apiClient";
import {
  ApuestasRecomendadasCategorizadas,
  PartidoResponse,
  PartidoCreate,
  PartidoAnalisisRequest,
  PartidoAnalisisResponse,
} from "../types";

/**
 * Cliente API para endpoints de partidos.
 * Combina /partidos (lectura/análisis) y /partidos-admin (alta).
 */
export const partidosApi = {
  /**
   * Lista todos los partidos registrados.
   * Mapea a: GET /partidos
   */
  list: async (): Promise<PartidoResponse[]> => {
    const { data } = await apiClient.get<PartidoResponse[]>(
      "/partidos"
    );
    return data;
  },

  /**
   * Crea un nuevo partido.
   * Mapea a: POST /partidos-admin/partidos
   */
  create: async (
    payload: PartidoCreate
  ): Promise<PartidoResponse> => {
    const { data } = await apiClient.post<PartidoResponse>(
      "/partidos-admin/partidos",
      payload
    );
    return data;
  },

  /**
   * Obtiene un partido por ID.
   * Mapea a: GET /partidos/{id}
   */
  getById: async (
    id: number | string
  ): Promise<PartidoResponse> => {
    const { data } = await apiClient.get<PartidoResponse>(
      `/partidos/${id}`
    );
    return data;
  },

  /**
   * Ejecuta el análisis IA de un partido.
   * Mapea a: POST /partidos/analizar
   */
  analizar: async (
    payload: PartidoAnalisisRequest
  ): Promise<PartidoAnalisisResponse> => {
    const { data } =
      await apiClient.post<PartidoAnalisisResponse>(
        "/partidos/analizar",
        payload
      );
    return data;
  },

  /**
   * Recomendaciones contextuales para un partido concreto.
   * Mapea a: GET /partidos/{id}/recomendaciones
   */
  getRecomendaciones: async (
    id: number | string,
    filters: {
      cantidad?: number;
      min_probabilidad?: number;
      auto_preparar?: boolean;
      lookback_partidos?: number;
      max_edad_analisis_min?: number;
    } = {}
  ): Promise<ApuestasRecomendadasCategorizadas> => {
    const { data } = await apiClient.get<ApuestasRecomendadasCategorizadas>(
      `/partidos/${id}/recomendaciones`,
      { params: filters },
    );
    return data;
  },
};
