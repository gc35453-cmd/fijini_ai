// src/api/mlAdmin.ts
import apiClient from "../lib/apiClient";
import { MlStatusResponse } from "../types";

export interface MlMetricsResponse {
  ok: boolean;
  message?: string;
  lines?: string[];
}

/**
 * Cliente API para endpoints de /ml (ML Admin)
 */
export const mlAdminApi = {
  /**
   * Estado actual del modelo (cargado, ruta, error, etc).
   * Mapea a: GET /ml/status
   */
  getStatus: async (): Promise<MlStatusResponse> => {
    const { data } = await apiClient.get<MlStatusResponse>(
      "/ml/status"
    );
    return data;
  },

  /**
   * Lectura de métricas / logs de entrenamiento.
   * Mapea a: GET /ml/metrics
   */
  getMetrics: async (): Promise<MlMetricsResponse> => {
    const { data } = await apiClient.get<MlMetricsResponse>(
      "/ml/metrics"
    );
    return data;
  },

  /**
   * Genera el dataset de entrenamiento desde la base de datos.
   * Mapea a: POST /ml/generate-dataset
   */
  generateDataset: async (): Promise<void> => {
    await apiClient.post("/ml/generate-dataset");
  },

  /**
   * Lanza el entrenamiento del modelo.
   * Mapea a: POST /ml/train
   */
  trainModel: async (): Promise<void> => {
    await apiClient.post("/ml/train");
  },

  /**
   * Recarga el modelo entrenado en memoria.
   * Mapea a: POST /ml/reload
   */
  reloadModel: async (): Promise<void> => {
    await apiClient.post("/ml/reload");
  },
};
