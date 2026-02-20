// src/features/analisis/AnalisisDetallePage.tsx
import React, { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useApi } from "../../hooks/useApi";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { AnalisisDetalle } from "../../types";

export const AnalisisDetallePage: React.FC = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const api = useApi();
  const [detail, setDetail] = useState<AnalisisDetalle | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadDetail = useCallback(async () => {
    if (!id) return;

    const safeUpdate = (fn: () => void) => {
      if (!mountedRef.current) return;
      fn();
    };

    safeUpdate(() => {
      setLoading(true);
      setError(null);
    });

    try {
      const res = await api.get<AnalisisDetalle>(`/analisis/${id}`);
      safeUpdate(() => setDetail(res.data));
    } catch (err) {
      console.error("Error cargando análisis", err);
      safeUpdate(() => {
        setError("No se pudo cargar el análisis. Intentá nuevamente.");
      });
    } finally {
      safeUpdate(() => setLoading(false));
    }
  }, [id, api]);

  useEffect(() => {
    if (!id) return;
    void loadDetail();
  }, [id, loadDetail]);

  if (!id) {
    return (
      <div className="space-y-4">
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          Falta el ID del análisis
        </div>
        <Button onClick={() => navigate("/analisis")}>Volver al historial</Button>
      </div>
    );
  }

  if (loading && !detail) return <div>Cargando...</div>;

  if (error && !detail) {
    return (
      <div className="space-y-4">
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          {error}
        </div>
        <Button onClick={() => void loadDetail()} isLoading={loading}>
          Reintentar
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {loading && detail && (
        <div className="text-sm text-muted-foreground">Cargando...</div>
      )}
      {error && detail && (
        <div className="flex items-start justify-between gap-3 bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive" role="alert">
          <span>{error}</span>
          <Button variant="outline" onClick={() => void loadDetail()} isLoading={loading}>
            Reintentar
          </Button>
        </div>
      )}
      <h1 className="text-2xl font-bold">
        Detalle análisis #{detail?.id ?? id}
      </h1>

      {detail ? (
        <Card title={`${detail.equipo_local} vs ${detail.equipo_visitante}`}>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
            <div>
              <h4 className="font-bold text-muted-foreground mb-2">Probabilidades</h4>
              <ul className="space-y-1 text-sm">
                <li className="flex justify-between">
                  <span>Local:</span>
                  <span className="font-mono">
                    {((detail.probabilidad_local ?? 0) * 100).toFixed(2)}%
                  </span>
                </li>
                <li className="flex justify-between">
                  <span>Empate:</span>
                  <span className="font-mono">
                    {((detail.probabilidad_empate ?? 0) * 100).toFixed(2)}%
                  </span>
                </li>
                <li className="flex justify-between">
                  <span>Visita:</span>
                  <span className="font-mono">
                    {((detail.probabilidad_visitante ?? 0) * 100).toFixed(2)}%
                  </span>
                </li>
              </ul>
            </div>

            <div>
              <h4 className="font-bold text-muted-foreground mb-2">Datos Kelly</h4>
              <p>
                Recomendación:{" "}
                <span className="font-semibold">
                  {detail.recomendacion}
                </span>
              </p>
              <p>
                Stake:{" "}
                <span className="font-semibold">
                  {detail.kelly_stake}
                </span>
              </p>
            </div>
          </div>
        </Card>
      ) : (
        <div className="text-sm text-muted-foreground">No se encontró el análisis.</div>
      )}
    </div>
  );
};
