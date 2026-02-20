import React, { useEffect, useState } from "react";
import { useApi } from "../../hooks/useApi";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Badge } from "../../components/ui/Badge";
import { MlStatusResponse } from "../../types";

export const MlAdminPage = () => {
  const api = useApi();
  const [status, setStatus] = useState<MlStatusResponse | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [loadingAction, setLoadingAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const refreshStatus = async () => {
    setError(null);
    try {
      const [statusRes, metricsRes] = await Promise.all([
        api.get<MlStatusResponse>("/ml/status"),
        api.get<{ lines?: string[] }>("/ml/metrics"),
      ]);

      setStatus(statusRes.data);
      setLogs(metricsRes.data.lines || []);
    } catch (error) {
      console.error("Error actualizando estado de ML", error);
      setError("No se pudo actualizar el estado del modelo.");
    }
  };


  useEffect(() => { refreshStatus(); }, []);

  const handleAction = async (action: string, endpoint: string) => {
    setLoadingAction(action);
    setError(null);
    setSuccess(null);
    try {
      await api.post(endpoint);
      setSuccess("Acción ejecutada correctamente.");
      await refreshStatus();
    } catch (e) {
      console.error("Error ejecutando acción ML", e);
      setError("No se pudo ejecutar la acción ML.");
    } finally {
      setLoadingAction(null);
    }
  };

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-foreground">Administración ML (XGBoost)</h1>

      {error && (
        <div
          className="flex items-start justify-between gap-4 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-destructive"
          role="alert"
        >
          <div className="text-sm">{error}</div>
          <button
            type="button"
            onClick={() => setError(null)}
            className="rounded-md px-2 py-1 text-destructive/70 hover:text-destructive hover:bg-destructive/10"
            aria-label="Cerrar"
          >
            X
          </button>
        </div>
      )}

      {success && (
        <div
          className="flex items-start justify-between gap-4 rounded-lg border border-primary/30 bg-primary/10 px-4 py-3 text-primary"
          role="status"
        >
          <div className="text-sm">{success}</div>
          <button
            type="button"
            onClick={() => setSuccess(null)}
            className="rounded-md px-2 py-1 text-primary/70 hover:text-primary hover:bg-primary/10"
            aria-label="Cerrar"
          >
            X
          </button>
        </div>
      )}

      <Card title="Estado del Modelo">
        <div className="flex items-center gap-4">
          <div className={`w-4 h-4 rounded-full ${status?.ok ? 'bg-primary' : 'bg-destructive'}`}></div>
          <span className="font-medium text-lg text-foreground">{status?.model === 'loaded' ? 'Modelo Cargado' : 'No cargado'}</span>
          {status?.path && <Badge>{status.path}</Badge>}
        </div>
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Button onClick={() => handleAction("dataset", "/ml/generate-dataset")} isLoading={loadingAction === "dataset"}>
            Generar Dataset
        </Button>
        <Button onClick={() => handleAction("train", "/ml/train")} isLoading={loadingAction === "train"} variant="danger">
            Entrenar Modelo
        </Button>
        <Button onClick={() => handleAction("reload", "/ml/reload")} isLoading={loadingAction === "reload"} variant="secondary">
            Recargar Modelo
        </Button>
      </div>

      <Card title="Logs de Entrenamiento">
        <div className="bg-secondary text-primary font-mono text-xs p-4 h-64 overflow-y-auto rounded-lg shadow-inner">
            {logs.length === 0 ? "Sin logs..." : logs.map((line, i) => (
                <div key={i}>{line}</div>
            ))}
        </div>
      </Card>
    </div>
  );
};
