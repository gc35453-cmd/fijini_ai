// src/api/partidos.ts
import apiClient from "../lib/apiClient";
import {
  ApuestasRecomendadasCategorizadas,
} from "../types";

/**
 * Cliente API para endpoints de partidos.
 */
export const partidosApi = {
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
