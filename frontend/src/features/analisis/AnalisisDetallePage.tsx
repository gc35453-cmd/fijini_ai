// src/features/analisis/AnalisisDetallePage.tsx
import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useApi } from "../../hooks/useApi";
import { Card } from "../../components/ui/Card";
import { AnalisisDetalle } from "../../types";

export const AnalisisDetallePage: React.FC = () => {
  const { id } = useParams();
  const api = useApi();
  const [detail, setDetail] = useState<AnalisisDetalle | null>(null);

  useEffect(() => {
    if (!id) return;
    api
      .get<AnalisisDetalle>(`/analisis/${id}`)
      .then((res) => setDetail(res.data))
      .catch((err) => {
        console.error("Error cargando análisis", err);
      });
  }, [id, api]);

  if (!detail) return <div>Cargando...</div>;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">
        Detalle análisis #{detail.id}
      </h1>

      <Card title={`${detail.equipo_local} vs ${detail.equipo_visitante}`}>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
          <div>
            <h4 className="font-bold text-gray-700 mb-2">Probabilidades</h4>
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
            <h4 className="font-bold text-gray-700 mb-2">Datos Kelly</h4>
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
    </div>
  );
};
