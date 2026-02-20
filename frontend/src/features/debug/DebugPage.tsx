import React, { useEffect, useState } from "react";
import apiClient from "../../lib/apiClient";
import type {
  AnalisisDetalle,
  AnalisisHistorialResponse,
  ApuestaHistorialResponse,
  ApuestaRecomendada,
  ApuestasRecomendadasCategorizadas,
  PartidoResponse,
} from "../../types";

const previewData = (data: unknown) => {
  if (typeof data === "string") {
    return data.length > 1200 ? `${data.slice(0, 1200)}...` : data;
  }
  return JSON.stringify(data, null, 2);
};

type DebugStatus = "idle" | "loading" | "success" | "error";

type DebugItem = {
  key: string;
  label: string;
  request: string;
  status: DebugStatus;
  data?: unknown;
  error?: string;
};

const createItems = (): Record<string, DebugItem> => {
  const entries: DebugItem[] = [
    { key: "root", label: "Root", request: "GET /", status: "idle" },
    { key: "health", label: "Health", request: "GET /health", status: "idle" },
    { key: "systemInfo", label: "System Info", request: "GET /system/info", status: "idle" },
    { key: "systemHealth", label: "System Health", request: "GET /system/health", status: "idle" },
    { key: "systemTables", label: "System Tables", request: "GET /system/db/tables", status: "idle" },
    { key: "mlStatus", label: "ML Status", request: "GET /ml/status", status: "idle" },
    { key: "mlMetrics", label: "ML Metrics", request: "GET /ml/metrics", status: "idle" },
    { key: "mlPredict", label: "ML Predict", request: "POST /ml/predict", status: "idle" },
    { key: "analisisResumen", label: "Analisis Resumen", request: "GET /analisis/stats/resumen", status: "idle" },
    { key: "analisisHistorial", label: "Analisis Historial", request: "GET /analisis/historial", status: "idle" },
    { key: "analisisDetalle", label: "Analisis Detalle", request: "GET /analisis/{analisis_id}", status: "idle" },
    { key: "analisisExportar", label: "Analisis Exportar", request: "GET /analisis/exportar", status: "idle" },
    { key: "apuestasRecomendar", label: "Apuestas Recomendar", request: "GET /apuestas/recomendar", status: "idle" },
    { key: "apuestasRecomendarCat", label: "Apuestas Recomendar Categorizadas", request: "GET /apuestas/recomendar/categorizadas", status: "idle" },
    { key: "apuestasHistorial", label: "Apuestas Historial", request: "GET /apuestas/historial", status: "idle" },
    { key: "apuestaDetalle", label: "Apuesta Detalle", request: "GET /apuestas/{apuesta_id}", status: "idle" },
    { key: "partidosList", label: "Partidos", request: "GET /partidos-admin/partidos", status: "idle" },
    { key: "partidoDetalle", label: "Partido Detalle", request: "GET /partidos-admin/partidos/{id}", status: "idle" },
  ];
  return Object.fromEntries(entries.map((entry) => [entry.key, entry]));
};

export const DebugPage: React.FC = () => {
  const [items, setItems] = useState<Record<string, DebugItem>>(createItems);
  const [mlPredictJson, setMlPredictJson] = useState<string>(
  JSON.stringify(
    {
      goles_local: 1,
      goles_visitante: 0,
      tiros_local: 3,
      tiros_visitante: 2,
      posesion_local: 55,
      posesion_visitante: 45,
      amarillas_local: 1,
      amarillas_visitante: 2,
      es_local: 1,
      liga: 1,
    },
    null,
    2
  )
);

  const updateItem = (key: string, patch: Partial<DebugItem>) => {
    setItems((prev) => ({
      ...prev,
      [key]: { ...prev[key], ...patch },
    }));
  };

  const run = async <T,>(key: string, fn: () => Promise<T>) => {
    updateItem(key, { status: "loading", error: undefined });
    try {
      const data = await fn();
      updateItem(key, { status: "success", data });
      return data;
    } catch (error) {
      const message = error instanceof Error ? error.message : "Error desconocido";
      updateItem(key, { status: "error", error: message });
      return null;
    }
  };


  const runMlPredict = async () => {
    let payload: unknown;
    try {
      payload = JSON.parse(mlPredictJson);
    } catch {
      updateItem("mlPredict", {
        status: "error",
        error: "JSON inválido. Debe ser un objeto JSON válido para Features.",
        data: undefined,
      });
      return;
    }

    await run("mlPredict", async () => (await apiClient.post("/ml/predict", payload)).data);
  };

  const fetchAll = async () => {
    await run("root", async () => (await apiClient.get("/")).data);
    await run("health", async () => (await apiClient.get("/health")).data);
    await run("systemInfo", async () => (await apiClient.get("/system/info")).data);
    await run("systemHealth", async () => (await apiClient.get("/system/health")).data);
    await run("systemTables", async () => (await apiClient.get("/system/db/tables")).data);
    await run("mlStatus", async () => (await apiClient.get("/ml/status")).data);
    await run("mlMetrics", async () => (await apiClient.get("/ml/metrics")).data);
    await run("analisisResumen", async () => (await apiClient.get("/analisis/stats/resumen")).data);

    const analisisHistorial = await run<AnalisisHistorialResponse>(
      "analisisHistorial",
      async () => (
        await apiClient.get<AnalisisHistorialResponse>("/analisis/historial", {
          params: {
            page: 1,
            page_size: 5,
          },
        })
      ).data
    );

    if (analisisHistorial?.analisis?.length) {
      const firstId = analisisHistorial.analisis[0]?.id;
      if (firstId !== undefined) {
        await run<AnalisisDetalle>("analisisDetalle", async () => (
          await apiClient.get<AnalisisDetalle>(`/analisis/${firstId}`)
        ).data);
      }
    }

    await run("analisisExportar", async () => (
      await apiClient.get("/analisis/exportar", {
        params: { formato: "json" },
        responseType: "text",
      })
    ).data);

    await run<ApuestaRecomendada[]>("apuestasRecomendar", async () => (
      await apiClient.get<ApuestaRecomendada[]>("/apuestas/recomendar", {
        params: { cantidad: 2, min_probabilidad: 0.5 },
      })
    ).data);

    await run<ApuestasRecomendadasCategorizadas>(
      "apuestasRecomendarCat",
      async () => (
        await apiClient.get<ApuestasRecomendadasCategorizadas>(
          "/apuestas/recomendar/categorizadas",
          {
            params: { cantidad: 10, min_probabilidad: 0.4 },
          }
        )
      ).data
    );

    const apuestasHistorial = await run<ApuestaHistorialResponse>(
      "apuestasHistorial",
      async () => (
        await apiClient.get<ApuestaHistorialResponse>("/apuestas/historial", {
          params: {
            page: 1,
            page_size: 5,
          },
        })
      ).data
    );

    if (apuestasHistorial?.apuestas?.length) {
      const firstId = apuestasHistorial.apuestas[0]?.id;
      if (firstId !== undefined) {
        await run("apuestaDetalle", async () => (
          await apiClient.get(`/apuestas/${firstId}`)
        ).data);
      }
    }

    const partidos = await run<PartidoResponse[]>("partidosList", async () => (
      await apiClient.get<PartidoResponse[]>("/partidos-admin/partidos")
    ).data);

    if (partidos?.length) {
      const firstId = partidos[0]?.id;
      if (firstId !== undefined) {
        await run("partidoDetalle", async () => (
          await apiClient.get(`/partidos-admin/partidos/${firstId}`)
        ).data);
      }
    }
  };

  useEffect(() => {
    void fetchAll();
  }, []);

  return (
    <div className="min-h-screen bg-background p-6">
      <div className="mx-auto max-w-4xl space-y-4">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-semibold text-foreground">Debug API</h1>
          <button
            className="rounded-md bg-secondary px-4 py-2 text-sm font-medium text-foreground border border-border"
            onClick={() => void fetchAll()}
          >
            Recargar
          </button>
        </div>

        {Object.values(items).map((item) => (
          <div key={item.key} className="rounded-lg bg-card border border-border p-4 shadow">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-semibold text-foreground">{item.label}</p>
                <p className="text-xs text-muted-foreground">{item.request}</p>
              </div>
              <span
                className={`rounded-full px-2 py-1 text-xs font-medium ${
                  item.status === "success"
                    ? "bg-primary/10 text-primary"
                    : item.status === "error"
                      ? "bg-destructive/10 text-destructive"
                      : item.status === "loading"
                        ? "bg-muted text-muted-foreground"
                        : "bg-muted text-muted-foreground/60"
                }`}
              >
                {item.status}
              </span>
            </div>

            {item.key === "mlPredict" && (
              <div className="mt-3 space-y-2">
                <label className="block text-xs font-medium text-muted-foreground">
                  Body (application/json)
                </label>
                <textarea
                  className="w-full rounded-md border border-border bg-card p-2 font-mono text-xs text-foreground"
                  rows={6}
                  value={mlPredictJson}
                  onChange={(e) => setMlPredictJson(e.target.value)}
                  placeholder='{"goles_local":1,"goles_visitante":0,"tiros_local":3,"tiros_visitante":2,"posesion_local":55,"posesion_visitante":45,"amarillas_local":1,"amarillas_visitante":2,"es_local":1,"liga":1}'
                />
                <div className="flex items-center justify-end">
                  <button
                    className="rounded-md bg-secondary px-3 py-2 text-xs font-medium text-foreground border border-border disabled:opacity-60"
                    onClick={() => void runMlPredict()}
                    disabled={item.status === "loading"}
                  >
                    Predict
                  </button>
                </div>
                <p className="text-xs text-muted-foreground">
                  Si responde 422, es validación del backend (schema Features).
                </p>
              </div>
            )}

            {item.error && (
              <p className="mt-2 text-sm text-destructive">{item.error}</p>
            )}
            {item.data !== undefined && (
              <pre className="mt-3 overflow-auto rounded-md bg-secondary p-3 text-xs text-foreground">
                {previewData(item.data)}
              </pre>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};
