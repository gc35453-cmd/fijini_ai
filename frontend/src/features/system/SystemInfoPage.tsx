import React, { useEffect, useState } from "react";
import { systemApi } from "../../api/system";
import { Card } from "../../components/ui/Card";
import { SystemTablesResponse } from "../../types";

export const SystemInfoPage = () => {
  const [tables, setTables] = useState<SystemTablesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fetchTables = async () => {
      try {
        setLoading(true);
        setError(null);
        const data = await systemApi.getTables();
        setTables(data);
      } catch (err) {
        console.error("Error cargando tablas del sistema", err);
        setError("No se pudo cargar la información de las tablas.");
      } finally {
        setLoading(false);
      }
    };

    fetchTables();
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-foreground">Información del Sistema</h1>
<Card title="Tablas de Base de Datos">
  {tables && (
    <p className="px-3 pb-2 text-xs text-muted-foreground">
      Total de tablas: {tables.total_tablas}
    </p>
  )}

  <table className="w-full text-left text-sm">
    <thead>
      <tr className="border-b border-border bg-muted">
        <th className="p-3">Tabla</th>
        <th className="p-3 text-right">Registros</th>
      </tr>
    </thead>
    <tbody>
      {loading && (
        <tr>
          <td colSpan={2} className="p-3 text-center text-muted-foreground">
            Cargando tablas...
          </td>
        </tr>
      )}

      {!loading && error && (
        <tr>
          <td colSpan={2} className="p-3 text-center text-destructive">
            {error}
          </td>
        </tr>
      )}

      {!loading && !error && tables?.tablas?.length === 0 && (
        <tr>
          <td colSpan={2} className="p-3 text-center text-muted-foreground">
            No hay datos de tablas.
          </td>
        </tr>
      )}

      {!loading &&
        !error &&
        tables?.tablas?.map((t, i) => (
          <tr key={i} className="border-b border-border">
            <td className="p-3 font-mono text-ring">{t.table}</td>
            <td className="p-3 text-right font-bold">{t.registros}</td>
          </tr>
        ))}
    </tbody>
  </table>
</Card>
    </div>
  );
};
