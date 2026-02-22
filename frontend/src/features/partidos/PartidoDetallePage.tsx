import React, { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { useApi } from "../../hooks/useApi";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Badge } from "../../components/ui/Badge";
import { PartidoResponse, PartidoAnalisisResponse } from "../../types";

function apiErrorDetail(error: unknown, fallback: string): string {
  const e = error as any;
  return (
    e?.data?.detail ||
    e?.response?.data?.detail ||
    e?.message ||
    fallback
  );
}

export const PartidoDetallePage = () => {
  const { id } = useParams();
  const api = useApi();
  const [partido, setPartido] = useState<PartidoResponse | null>(null);
  const [analisis, setAnalisis] = useState<PartidoAnalisisResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingPartido, setLoadingPartido] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [analisisError, setAnalisisError] = useState<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadPartido = React.useCallback(async () => {
    const safeUpdate = (fn: () => void) => {
      if (!mountedRef.current) return;
      fn();
    };

    if (!id) {
      safeUpdate(() => {
        setError("ID de partido inválido.");
        setLoadingPartido(false);
      });
      return;
    }
    safeUpdate(() => {
      setLoadingPartido(true);
      setError(null);
    });
    try {
      const res = await api.get<PartidoResponse>(`/partidos/${id}`);
      safeUpdate(() => setPartido(res.data));
    } catch (e: any) {
      safeUpdate(() => {
        setError(apiErrorDetail(e, "Error al cargar partido"));
        setPartido(null);
      });
    } finally {
      safeUpdate(() => setLoadingPartido(false));
    }
  }, [id, api]);

  useEffect(() => {
    void loadPartido();
  }, [loadPartido]);

  const runAnalisis = async () => {
    if (!partido) return;
    if (mountedRef.current) {
      setLoading(true);
      setAnalisisError(null);
    }
    try {
      const payload = {
        equipo_local: partido.equipo_local,
        equipo_visitante: partido.equipo_visitante,
        liga: partido.liga,
        fecha: partido.fecha,
      };
      const res = await api.post<PartidoAnalisisResponse>("/partidos/analizar", payload);
      if (mountedRef.current) {
        setAnalisis(res.data);
      }
    } catch (e) {
      if (mountedRef.current) {
        setAnalisisError("No se pudo ejecutar el análisis. Intentá nuevamente.");
      }
    } finally {
      if (mountedRef.current) {
        setLoading(false);
      }
    }
  };

  if (loadingPartido) return <div className="text-muted-foreground">Cargando partido...</div>;
  if (error) {
    return (
      <div className="space-y-4">
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          {error}
        </div>
        <Button onClick={() => void loadPartido()}>Reintentar</Button>
      </div>
    );
  }
  if (!partido) return <div className="text-muted-foreground">No se encontró el partido.</div>;

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <h1 className="text-2xl font-bold text-foreground">Detalle del Partido</h1>
        <Button onClick={runAnalisis} isLoading={loading}>Ejecutar Análisis IA</Button>
      </div>

      {analisisError && (
        <div className="flex items-start justify-between gap-3 bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive" role="alert">
          <span>{analisisError}</span>
          <button
            type="button"
            className="text-xs font-semibold text-destructive hover:text-foreground transition-colors"
            onClick={() => setAnalisisError(null)}
            aria-label="Cerrar error de análisis"
          >
            Cerrar
          </button>
        </div>
      )}

      <Card className="text-center py-8">
        <div className="flex justify-center items-center gap-8">
            <div className="text-2xl font-bold text-foreground">{partido.equipo_local}</div>
            <div className="text-muted-foreground font-medium text-sm">VS</div>
            <div className="text-2xl font-bold text-foreground">{partido.equipo_visitante}</div>
        </div>
        <div className="mt-4 text-muted-foreground">
            {partido.liga} • {partido.fecha ? new Date(partido.fecha).toLocaleString() : "Fecha Pendiente"}
        </div>
      </Card>

      {analisis && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 animate-in fade-in slide-in-from-bottom-4 duration-500">
            <Card title="Predicción del Modelo">
                <div className="space-y-4">
                    <div className="flex justify-between text-sm font-medium text-foreground">
                        <span>Local</span>
                        <span>{(analisis.prediccion.win_prob_local * 100).toFixed(1)}%</span>
                    </div>
                    <div className="w-full bg-muted rounded-full h-2.5">
                        <div className="bg-ring h-2.5 rounded-full" style={{ width: `${analisis.prediccion.win_prob_local * 100}%` }}></div>
                    </div>

                    <div className="flex justify-between text-sm font-medium text-foreground">
                        <span>Empate</span>
                        <span>{(analisis.prediccion.draw_prob * 100).toFixed(1)}%</span>
                    </div>
                    <div className="w-full bg-muted rounded-full h-2.5">
                        <div className="bg-accent-amber h-2.5 rounded-full" style={{ width: `${analisis.prediccion.draw_prob * 100}%` }}></div>
                    </div>

                    <div className="flex justify-between text-sm font-medium text-foreground">
                        <span>Visitante</span>
                        <span>{(analisis.prediccion.win_prob_visitante * 100).toFixed(1)}%</span>
                    </div>
                    <div className="w-full bg-muted rounded-full h-2.5">
                        <div className="bg-destructive h-2.5 rounded-full" style={{ width: `${analisis.prediccion.win_prob_visitante * 100}%` }}></div>
                    </div>

                    <div className="mt-4 pt-4 border-t border-border flex justify-between">
                        <span className="text-muted-foreground">Confianza del modelo:</span>
                        <Badge color="blue">{(analisis.confianza * 100).toFixed(0)}%</Badge>
                    </div>
                </div>
            </Card>

            <Card title="Estrategia Kelly">
                <div className="flex flex-col gap-3">
                    <div className="flex justify-between">
                        <span className="text-muted-foreground">Recomendación:</span>
                        <span className="font-bold text-foreground">{analisis.kelly.recomendacion}</span>
                    </div>
                    <div className="flex justify-between">
                        <span className="text-muted-foreground">Stake Sugerido:</span>
                        <span className="font-mono text-ring">{(analisis.kelly.apuesta_sugerida || 0) * 100}%</span>
                    </div>
                    <div className="flex justify-between">
                        <span className="text-muted-foreground">Monto (Bank 1000):</span>
                        <span className="font-mono text-primary">${analisis.kelly.amount?.toFixed(2)}</span>
                    </div>
                    <div className="flex justify-between">
                        <span className="text-muted-foreground">Valor Esperado (EV):</span>
                        <span className="font-mono text-accent-magenta">{analisis.kelly.ev?.toFixed(4)}</span>
                    </div>
                </div>
            </Card>
        </div>
      )}
    </div>
  );
};
