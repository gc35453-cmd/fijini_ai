import React, { useEffect, useState } from "react";
import { useApi } from "../../hooks/useApi";
import { Card } from "../../components/ui/Card";
import { Badge } from "../../components/ui/Badge";
import { ApuestaResponse } from "../../types";

export const ApuestasHistorialPage = () => {
  const api = useApi();
  const [apuestas, setApuestas] = useState<ApuestaResponse[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get("/apuestas/historial")
      .then(res => setApuestas(res.data?.apuestas ?? []))
      .catch(() => setError("Error al cargar el historial de apuestas."));
  }, [api]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-foreground">Mis Apuestas</h1>
      {error && <p className="text-destructive text-sm">{error}</p>}
      <Card>
        <table className="w-full text-left">
            <thead>
                <tr className="bg-muted border-b border-border">
                    <th className="p-3">ID</th>
                    <th className="p-3">Tipo</th>
                    <th className="p-3">Monto</th>
                    <th className="p-3">Estado</th>
                </tr>
            </thead>
            <tbody>
                {apuestas.map(a => (
                    <tr key={a.id} className="border-b border-border">
                        <td className="p-3">#{a.id}</td>
                        <td className="p-3">{a.tipo}</td>
                        <td className="p-3 font-mono">${a.monto}</td>
                        <td className="p-3">
                            <Badge color={a.estado === 'ganada' ? 'green' : a.estado === 'perdida' ? 'red' : 'gray'}>
                                {a.estado}
                            </Badge>
                        </td>
                    </tr>
                ))}
            </tbody>
        </table>
      </Card>
    </div>
  );
};
