// src/api/partidos.ts
import apiClient from "../lib/apiClient";
import {
  PartidoResponse,
  PartidoCreate,
  PartidoAnalisisRequest,
  PartidoAnalisisResponse,
} from "../types";

/**
 * Cliente API para endpoints de partidos.
 * Combina /partidos-admin y /partidos (análisis).
 */
export const partidosApi = {
  /**
   * Lista todos los partidos registrados.
   * Mapea a: GET /partidos-admin/partidos
   */
  list: async (): Promise<PartidoResponse[]> => {
    const { data } = await apiClient.get<PartidoResponse[]>(
      "/partidos-admin/partidos"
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
   * Mapea a: GET /partidos-admin/partidos/{id}
   */
  getById: async (
    id: number | string
  ): Promise<PartidoResponse> => {
    const { data } = await apiClient.get<PartidoResponse>(
      `/partidos-admin/partidos/${id}`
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
};
