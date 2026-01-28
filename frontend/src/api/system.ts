// src/api/system.ts
import apiClient from "../lib/apiClient";
import {
  SystemInfoResponse,
  SystemHealthResponse,
  SystemTablesResponse,
} from "../types";

/**
 * Cliente API para endpoints de /system
 */
export const systemApi = {
  /**
   * Información general del sistema (Dashboard).
   * Mapea a: GET /system/info
   */
  getInfo: async (): Promise<SystemInfoResponse> => {
    const { data } = await apiClient.get<SystemInfoResponse>(
      "/system/info"
    );
    return data;
  },

  /**
   * Healthcheck del sistema / backend.
   * Mapea a: GET /system/health
   */
  getHealth: async (): Promise<SystemHealthResponse> => {
    const { data } = await apiClient.get<SystemHealthResponse>(
      "/system/health"
    );
    return data;
  },

  /**
   * Información de tablas y registros (SystemInfoPage).
   * Mapea a: GET /system/db/tables
   */
  getTables: async (): Promise<SystemTablesResponse> => {
    const { data } = await apiClient.get<SystemTablesResponse>(
      "/system/db/tables"
    );
    return data;
  },
};
