import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "../../hooks/useApi";
import type { AnalisisDetalle, AnalisisHistorialResponse } from "../../types";
import { FilterBar } from "./components/FilterBar";
import { StatsOverview } from "./components/StatsOverview";
import { AnalisisTable } from "./components/AnalisisTable";
import { AnalisisDetailPanel } from "./components/AnalisisDetailPanel";
import { toDetailVM, toRowVM, type AnalisisCategory, type StatsResumenResponse, type AnalisisDetailVM, type AnalisisRowVM } from "./viewModels";

type CategoryFilter = "ALL" | AnalisisCategory;

export const AnalisisHistorialPage: React.FC = () => {
  const api = useApi();
  const navigate = useNavigate();

  const [data, setData] = useState<AnalisisHistorialResponse | null>(null);
  const [stats, setStats] = useState<StatsResumenResponse | null>(null);

  const [loading, setLoading] = useState(false);
  const [loadingStats, setLoadingStats] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);

  // Filtros (draft) – se editan en UI, pero no disparan fetch hasta "Aplicar".
  const [equipo, setEquipo] = useState("");
  const [fechaDesde, setFechaDesde] = useState("");
  const [fechaHasta, setFechaHasta] = useState("");

  // Filtros aplicados – estos sí disparan fetch.
  const [appliedEquipo, setAppliedEquipo] = useState("");
  const [appliedFechaDesde, setAppliedFechaDesde] = useState("");
  const [appliedFechaHasta, setAppliedFechaHasta] = useState("");
  const [category, setCategory] = useState<CategoryFilter>("ALL");

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<AnalisisDetailVM | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  // Cache de detalles (evita refetch al cambiar de fila)
  const detailCache = useRef<Map<number, AnalisisDetailVM>>(new Map());

  const buildHistorialQuery = useCallback(() => {
    const params = new URLSearchParams();
    params.set("page", String(page));
    params.set("page_size", String(pageSize));

    if (appliedEquipo.trim()) params.set("equipo", appliedEquipo.trim());
    if (appliedFechaDesde) params.set("fecha_desde", appliedFechaDesde);
    if (appliedFechaHasta) params.set("fecha_hasta", appliedFechaHasta);

    return `/analisis/historial?${params.toString()}`;
  }, [appliedEquipo, appliedFechaDesde, appliedFechaHasta, page, pageSize]);

  const fetchHistorial = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const url = buildHistorialQuery();
      const res = await api.get<AnalisisHistorialResponse>(url);
      setData(res.data);
    } catch (e: any) {
      console.error(e);
      setError("No se pudo cargar el historial de análisis.");
    } finally {
      setLoading(false);
    }
  }, [api, buildHistorialQuery]);

  const fetchStats = useCallback(async () => {
    setLoadingStats(true);
    try {
      const res = await api.get<StatsResumenResponse>("/analisis/stats/resumen");
      setStats(res.data);
    } catch (e) {
      console.warn("No se pudieron cargar stats/resumen", e);
    } finally {
      setLoadingStats(false);
    }
  }, [api]);

  const loadDetail = useCallback(
    async (id: number) => {
      const cached = detailCache.current.get(id);
      if (cached) {
        setDetail(cached);
        return;
      }

      setLoadingDetail(true);
      try {
        const res = await api.get<AnalisisDetalle>(`/analisis/${id}`);
        const vm = toDetailVM(res.data);
        detailCache.current.set(id, vm);
        setDetail(vm);
      } catch (e) {
        console.warn("No se pudo cargar detalle de análisis", e);
        setDetail(null);
      } finally {
        setLoadingDetail(false);
      }
    },
    [api],
  );

  // Carga inicial
  useEffect(() => {
    fetchStats();
  }, [fetchStats]);

  // Refetch historial al cambiar paginación/filtros
  useEffect(() => {
    fetchHistorial();
  }, [fetchHistorial]);

  const rowsAll = useMemo(() => (data?.analisis ?? []).map(toRowVM), [data]);

  const rows = useMemo(() => {
    if (category === "ALL") return rowsAll;
    return rowsAll.filter((r) => r.category === category);
  }, [category, rowsAll]);

  // Selección automática (primera fila) si no hay selección válida
  useEffect(() => {
    if (rows.length === 0) {
      setSelectedId(null);
      setDetail(null);
      return;
    }
    if (selectedId == null || !rows.some((r) => r.id === selectedId)) {
      setSelectedId(rows[0].id);
    }
  }, [rows, selectedId]);

  // Cargar detalle al seleccionar
  useEffect(() => {
    if (selectedId == null) return;
    loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const selectedRow: AnalisisRowVM | null = useMemo(() => {
    if (selectedId == null) return null;
    return rowsAll.find((r) => r.id === selectedId) ?? null;
  }, [rowsAll, selectedId]);

  const handleApply = () => {
    setAppliedEquipo(equipo);
    setAppliedFechaDesde(fechaDesde);
    setAppliedFechaHasta(fechaHasta);
    setPage(1);
  };

  const handleClear = () => {
    setEquipo("");
    setFechaDesde("");
    setFechaHasta("");
    setCategory("ALL");
    setAppliedEquipo("");
    setAppliedFechaDesde("");
    setAppliedFechaHasta("");
    setPage(1);
  };

  const handleRefresh = () => {
    fetchHistorial();
    fetchStats();
  };

  const handleView = (id: number) => {
    setSelectedId(id);
    void loadDetail(id);
  };

  const handleDelete = async (id: number) => {
    const ok = confirm(`¿Eliminar el análisis #${id}?`);
    if (!ok) return;

    try {
      setDeleteError(null);
      await api.delete(`/analisis/${id}`);
      detailCache.current.delete(id);
      // Recargar
      await fetchHistorial();
      await fetchStats();
    } catch (e) {
      console.error(e);
      setDeleteError("No se pudo eliminar el análisis.");
    }
  };

  const exportUrl = (format: "csv" | "json") => {
    const params = new URLSearchParams();
    params.set("formato", format);
    if (appliedEquipo.trim()) params.set("equipo", appliedEquipo.trim());
    if (appliedFechaDesde) params.set("fecha_desde", appliedFechaDesde);
    if (appliedFechaHasta) params.set("fecha_hasta", appliedFechaHasta);
    return `/analisis/exportar?${params.toString()}`;
  };

  const openBackendUrl = (path: string) => {
    const base = String((api as any)?.defaults?.baseURL ?? "");
    const cleanBase = base.replace(/\/+$/, "");
    const url = cleanBase ? `${cleanBase}${path}` : path;
    window.open(url, "_blank");
  };

  const handleExportCsv = () => {
    openBackendUrl(exportUrl("csv"));
  };

  const handleExportJson = () => {
    openBackendUrl(exportUrl("json"));
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-2xl font-bold text-foreground">Historial de análisis</h1>
        <p className="text-sm text-muted-foreground">
          Explorá tus análisis, filtrá por equipo/fechas y abrí el detalle para revisar probabilidades y stake.
        </p>
      </div>

      {error ? (
        <div className="rounded-2xl border border-accent-red/30 bg-accent-red/10 p-4 text-sm text-foreground">
          {error}
        </div>
      ) : null}

      {deleteError ? (
        <div
          className="flex items-start justify-between gap-3 rounded-2xl border border-accent-red/30 bg-accent-red/10 p-4 text-sm text-foreground"
          role="alert"
        >
          <span>{deleteError}</span>
          <button
            type="button"
            className="text-xs font-semibold text-foreground hover:text-foreground transition-colors"
            onClick={() => setDeleteError(null)}
            aria-label="Cerrar error de eliminación"
          >
            Cerrar
          </button>
        </div>
      ) : null}

      <StatsOverview stats={stats} filteredTotal={rows.length} loading={loadingStats} />

      <FilterBar
        equipo={equipo}
        onEquipoChange={setEquipo}
        fechaDesde={fechaDesde}
        onFechaDesdeChange={setFechaDesde}
        fechaHasta={fechaHasta}
        onFechaHastaChange={setFechaHasta}
        category={category}
        onCategoryChange={setCategory}
        pageSize={pageSize}
        onPageSizeChange={(n) => {
          setPageSize(n);
          setPage(1);
        }}
        onApply={handleApply}
        onClear={handleClear}
        onRefresh={handleRefresh}
        onExportCsv={handleExportCsv}
        onExportJson={handleExportJson}
        loading={loading}
      />

      <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
        <AnalisisTable
          rows={rows}
          selectedId={selectedId}
          onSelect={(id) => setSelectedId(id)}
          onView={handleView}
          onDelete={handleDelete}
          page={data?.page ?? page}
          totalPages={data?.total_pages ?? 1}
          hasPrev={!!data?.has_prev}
          hasNext={!!data?.has_next}
          onPrev={() => setPage((p) => Math.max(1, p - 1))}
          onNext={() => setPage((p) => p + 1)}
          loading={loading}
        />

        <AnalisisDetailPanel row={selectedRow} detail={detail} loading={loadingDetail} onDelete={handleDelete} />
      </div>
    </div>
  );
};
