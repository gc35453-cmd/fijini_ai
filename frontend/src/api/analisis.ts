// src/api/analisis.ts
import apiClient from "../lib/apiClient";
import {
  AnalisisHistorialResponse,
  AnalisisDetalle,
} from "../types";

export interface AnalisisHistorialFilters {
  page?: number;
  page_size?: number;
  equipo?: string;
  fecha_desde?: string;
  fecha_hasta?: string;
}

export interface AnalisisBulkDeleteResponse {
  eliminados: number;
  ids_solicitados: number;
  ids: number[];
}

/**
 * Cliente API para endpoints de /analisis
 */
export const analisisApi = {
  /**
   * Obtiene el historial de análisis con filtros y paginación.
   * Mapea a: GET /analisis/historial
   */
  getHistorial: async (
    filters: AnalisisHistorialFilters = {}
  ): Promise<AnalisisHistorialResponse> => {
    const {
      page = 1,
      page_size = 10,
      equipo,
      fecha_desde,
      fecha_hasta,
    } = filters;

    const params: Record<string, unknown> = {
      page,
      page_size,
    };

    if (equipo && equipo.trim()) params.equipo = equipo.trim();
    if (fecha_desde) params.fecha_desde = fecha_desde;
    if (fecha_hasta) params.fecha_hasta = fecha_hasta;

    const { data } = await apiClient.get<AnalisisHistorialResponse>(
      "/analisis/historial",
      { params }
    );
    return data;
  },

  /**
   * Obtiene el detalle completo de un análisis.
   * Mapea a: GET /analisis/{analisis_id}
   */
  getDetalle: async (
    id: number | string
  ): Promise<AnalisisDetalle> => {
    const { data } = await apiClient.get<AnalisisDetalle>(
      `/analisis/${id}`
    );
    return data;
  },

  /**
   * Elimina un análisis concreto.
   * Mapea a: DELETE /analisis/{analisis_id}
   */
  delete: async (id: number | string): Promise<void> => {
    await apiClient.delete(`/analisis/${id}`);
  },

  /**
   * Elimina múltiples análisis a la vez.
   * Mapea a: DELETE /analisis/bulk
   * Body: [id1, id2, ...]
   */
  deleteBulk: async (
    ids: number[]
  ): Promise<AnalisisBulkDeleteResponse> => {
    const { data } =
      await apiClient.delete<AnalisisBulkDeleteResponse>(
        "/analisis/bulk",
        {
          data: ids,
        }
      );
    return data;
  },

  /**
   * Resumen de estadísticas de análisis (usado en el Dashboard).
   * Mapea a: GET /analisis/stats/resumen
   *
   * Lo dejamos genérico porque el shape de stats es flexible.
   */
  getResumenStats: async <T = any>(): Promise<T> => {
    const { data } = await apiClient.get<T>(
      "/analisis/stats/resumen"
    );
    return data;
  },

  /**
   * Exporta el historial de análisis en CSV o JSON.
   * Mapea a: GET /analisis/exportar
   *
   * Devuelve un Blob para que puedas descargar el archivo.
   */
  exportar: async (
    formato: "csv" | "json",
    filters: Omit<
      AnalisisHistorialFilters,
      "page" | "page_size"
    > = {}
  ): Promise<Blob> => {
    const params: Record<string, unknown> = {
      formato,
    };

    if (filters.equipo && filters.equipo.trim()) {
      params.equipo = filters.equipo.trim();
    }
    if (filters.fecha_desde) {
      params.fecha_desde = filters.fecha_desde;
    }
    if (filters.fecha_hasta) {
      params.fecha_hasta = filters.fecha_hasta;
    }

    const response = await apiClient.get("/analisis/exportar", {
      params,
      responseType: "blob",
    });

    return response.data;
  },
};
