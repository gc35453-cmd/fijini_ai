// src/api/system.ts
import apiClient from "../lib/apiClient";
import {
  SystemTablesResponse,
} from "../types";

/**
 * Cliente API para endpoints de /system
 */
export const systemApi = {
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
