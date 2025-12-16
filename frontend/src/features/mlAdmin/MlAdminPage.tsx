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

  const refreshStatus = async () => {
  try {
    const [statusRes, metricsRes] = await Promise.all([
      api.get<MlStatusResponse>("/ml/status"),
      api.get<{ lines?: string[] }>("/ml/metrics"),
    ]);

    setStatus(statusRes.data);
    setLogs(metricsRes.data.lines || []);
  } catch (error) {
    console.error("Error actualizando estado de ML", error);
    alert("No se pudo actualizar el estado del modelo. Revisa la consola.");
  }
};


  useEffect(() => { refreshStatus(); }, []);

  const handleAction = async (action: string, endpoint: string) => {
    setLoadingAction(action);
    try {
      await api.post(endpoint);
      await refreshStatus();
    } catch (e) {
      alert("Error ejecutando acción ML");
    } finally {
      setLoadingAction(null);
    }
  };

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Administración ML (XGBoost)</h1>

      <Card title="Estado del Modelo">
        <div className="flex items-center gap-4">
          <div className={`w-4 h-4 rounded-full ${status?.ok ? 'bg-green-500' : 'bg-red-500'}`}></div>
          <span className="font-medium text-lg">{status?.model === 'loaded' ? 'Modelo Cargado' : 'No cargado'}</span>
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
        <div className="bg-slate-900 text-green-400 font-mono text-xs p-4 h-64 overflow-y-auto rounded-lg shadow-inner">
            {logs.length === 0 ? "Sin logs..." : logs.map((line, i) => (
                <div key={i}>{line}</div>
            ))}
        </div>
      </Card>
    </div>
  );
};