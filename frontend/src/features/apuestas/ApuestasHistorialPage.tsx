import React, { useEffect, useMemo, useState } from "react";
import { Card } from "../../components/ui/Card";
import { Badge } from "../../components/ui/Badge";
import { apuestasApi } from "../../api/apuestas";
import type { ApuestaResponse, EstadoApuesta } from "../../types";

export const ApuestasHistorialPage = () => {
  const [apuestas, setApuestas] = useState<ApuestaResponse[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState<number>(1);
  const [total, setTotal] = useState<number>(0);
  const [totalPages, setTotalPages] = useState<number>(1);

  const [draftEstado, setDraftEstado] = useState<EstadoApuesta | "ALL">("ALL");
  const [draftFechaDesde, setDraftFechaDesde] = useState<string>("");
  const [draftFechaHasta, setDraftFechaHasta] = useState<string>("");
  const [draftPartidoId, setDraftPartidoId] = useState<string>("");

  const [estado, setEstado] = useState<EstadoApuesta | "ALL">("ALL");
  const [fechaDesde, setFechaDesde] = useState<string>("");
  const [fechaHasta, setFechaHasta] = useState<string>("");
  const [partidoId, setPartidoId] = useState<number | undefined>(undefined);

  const load = async (currentPage: number) => {
    setLoading(true);
    setError(null);
    try {
      const res = await apuestasApi.getHistorial({
        page: currentPage,
        page_size: 20,
        estado: estado === "ALL" ? undefined : estado,
        fecha_desde: fechaDesde || undefined,
        fecha_hasta: fechaHasta || undefined,
        partido_id: partidoId,
      });
      setApuestas(res.apuestas ?? []);
      setTotal(res.total ?? 0);
      setTotalPages(res.total_pages ?? 1);
    } catch {
      setApuestas([]);
      setError("Error al cargar el historial de apuestas.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(page);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, estado, fechaDesde, fechaHasta, partidoId]);

  const applyFilters = () => {
    const parsedPartidoId = Number(draftPartidoId);
    setEstado(draftEstado);
    setFechaDesde(draftFechaDesde);
    setFechaHasta(draftFechaHasta);
    setPartidoId(Number.isFinite(parsedPartidoId) && parsedPartidoId > 0 ? parsedPartidoId : undefined);
    setPage(1);
  };

  const clearFilters = () => {
    setDraftEstado("ALL");
    setDraftFechaDesde("");
    setDraftFechaHasta("");
    setDraftPartidoId("");
    setEstado("ALL");
    setFechaDesde("");
    setFechaHasta("");
    setPartidoId(undefined);
    setPage(1);
  };

  const statusSummary = useMemo(() => {
    const acc = {
      pendiente: 0,
      ganada: 0,
      perdida: 0,
      anulada: 0,
    };
    for (const apuesta of apuestas) {
      if (apuesta.estado in acc) {
        acc[apuesta.estado] += 1;
      }
    }
    return acc;
  }, [apuestas]);

  const statusLabel = (value: EstadoApuesta) => {
    if (value === "pendiente") return "Pendiente";
    if (value === "ganada") return "Ganada";
    if (value === "perdida") return "Perdida";
    return "Anulada";
  };

  const statusBadgeColor = (value: EstadoApuesta) => {
    if (value === "ganada") return "green" as const;
    if (value === "perdida") return "red" as const;
    if (value === "pendiente") return "blue" as const;
    return "gray" as const;
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-foreground">Mis Apuestas</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Seguimiento de apuestas registradas y su estado real.
        </p>
      </div>

      <Card>
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-3">
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Estado
            <select
              value={draftEstado}
              onChange={(e) => setDraftEstado(e.target.value as EstadoApuesta | "ALL")}
              className="bg-background border border-border rounded-lg px-3 py-2 text-sm text-foreground"
            >
              <option value="ALL">Todos</option>
              <option value="pendiente">Pendiente</option>
              <option value="ganada">Ganada</option>
              <option value="perdida">Perdida</option>
              <option value="anulada">Anulada</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Fecha desde (partido)
            <input
              type="date"
              value={draftFechaDesde}
              onChange={(e) => setDraftFechaDesde(e.target.value)}
              className="bg-background border border-border rounded-lg px-3 py-2 text-sm text-foreground"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Fecha hasta (partido)
            <input
              type="date"
              value={draftFechaHasta}
              onChange={(e) => setDraftFechaHasta(e.target.value)}
              className="bg-background border border-border rounded-lg px-3 py-2 text-sm text-foreground"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Partido ID
            <input
              type="number"
              min={1}
              value={draftPartidoId}
              onChange={(e) => setDraftPartidoId(e.target.value)}
              placeholder="Ej: 123"
              className="bg-background border border-border rounded-lg px-3 py-2 text-sm text-foreground"
            />
          </label>

          <div className="flex items-end gap-2">
            <button
              type="button"
              onClick={applyFilters}
              className="px-4 py-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-sm font-semibold"
            >
              Filtrar
            </button>
            <button
              type="button"
              onClick={clearFilters}
              className="px-4 py-2 rounded-lg border border-border bg-secondary hover:bg-secondary/80 text-foreground text-sm font-semibold"
            >
              Limpiar
            </button>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Card className="p-3">
          <div className="text-xs text-muted-foreground">Pendientes (página)</div>
          <div className="text-lg font-bold text-foreground">{statusSummary.pendiente}</div>
        </Card>
        <Card className="p-3">
          <div className="text-xs text-muted-foreground">Ganadas (página)</div>
          <div className="text-lg font-bold text-primary">{statusSummary.ganada}</div>
        </Card>
        <Card className="p-3">
          <div className="text-xs text-muted-foreground">Perdidas (página)</div>
          <div className="text-lg font-bold text-destructive">{statusSummary.perdida}</div>
        </Card>
        <Card className="p-3">
          <div className="text-xs text-muted-foreground">Total (filtro)</div>
          <div className="text-lg font-bold text-foreground">{total}</div>
        </Card>
      </div>

      {error && <p className="text-destructive text-sm">{error}</p>}
      <Card>
        <table className="w-full text-left">
            <thead>
                <tr className="bg-muted border-b border-border">
                    <th className="p-3">ID</th>
                    <th className="p-3">Partido</th>
                    <th className="p-3">Tipo</th>
                    <th className="p-3">Monto</th>
                    <th className="p-3">Estado</th>
                </tr>
            </thead>
            <tbody>
                {loading && (
                  <tr>
                    <td className="p-3 text-muted-foreground" colSpan={5}>
                      Cargando historial...
                    </td>
                  </tr>
                )}
                {!loading && apuestas.map(a => (
                    <tr key={a.id} className="border-b border-border">
                        <td className="p-3">#{a.id}</td>
                        <td className="p-3">#{a.partido_id}</td>
                        <td className="p-3">{a.tipo}</td>
                        <td className="p-3 font-mono">${a.monto}</td>
                        <td className="p-3">
                            <Badge color={statusBadgeColor(a.estado)}>
                                {statusLabel(a.estado)}
                            </Badge>
                        </td>
                    </tr>
                ))}
                {!loading && apuestas.length === 0 && (
                  <tr>
                    <td className="p-3 text-muted-foreground" colSpan={5}>
                      No hay apuestas para los filtros seleccionados.
                    </td>
                  </tr>
                )}
            </tbody>
        </table>
      </Card>

      <div className="flex items-center justify-between">
        <p className="text-xs text-muted-foreground">
          Página {page} de {totalPages}
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="px-3 py-1.5 rounded-lg border border-border bg-secondary hover:bg-secondary/80 text-sm disabled:opacity-50"
            disabled={page <= 1 || loading}
            onClick={() => setPage((prev) => Math.max(1, prev - 1))}
          >
            Anterior
          </button>
          <button
            type="button"
            className="px-3 py-1.5 rounded-lg border border-border bg-secondary hover:bg-secondary/80 text-sm disabled:opacity-50"
            disabled={page >= totalPages || loading}
            onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))}
          >
            Siguiente
          </button>
        </div>
      </div>
    </div>
  );
};
