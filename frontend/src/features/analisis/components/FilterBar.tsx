import React from "react";
import { Calendar, Download, RefreshCw, Search, X } from "lucide-react";
import type { AnalisisCategory } from "../viewModels";

type CategoryFilter = "ALL" | AnalisisCategory;

interface FilterBarProps {
  equipo: string;
  onEquipoChange: (v: string) => void;
  fechaDesde: string;
  onFechaDesdeChange: (v: string) => void;
  fechaHasta: string;
  onFechaHastaChange: (v: string) => void;
  category: CategoryFilter;
  onCategoryChange: (v: CategoryFilter) => void;
  pageSize: number;
  onPageSizeChange: (n: number) => void;
  onApply: () => void;
  onClear: () => void;
  onRefresh: () => void;
  onExportCsv: () => void;
  onExportJson: () => void;
  loading?: boolean;
}

const catLabel = (c: CategoryFilter): string => {
  if (c === "ALL") return "Todos";
  if (c === "PRO") return "Pro";
  if (c === "VALUE") return "Valor";
  return "Soñadoras";
};

const catStyles = (c: CategoryFilter): string => {
  if (c === "PRO") return "border-primary/30 text-primary bg-primary/10";
  if (c === "VALUE") return "border-accent-amber/30 text-accent-amber bg-accent-amber/10";
  if (c === "DREAMER") return "border-accent-magenta/30 text-accent-magenta bg-accent-magenta/10";
  return "border-[#262e54] text-text-muted bg-transparent";
};

export const FilterBar: React.FC<FilterBarProps> = ({
  equipo,
  onEquipoChange,
  fechaDesde,
  onFechaDesdeChange,
  fechaHasta,
  onFechaHastaChange,
  category,
  onCategoryChange,
  pageSize,
  onPageSizeChange,
  onApply,
  onClear,
  onRefresh,
  onExportCsv,
  onExportJson,
  loading,
}) => {
  const categories: CategoryFilter[] = ["ALL", "PRO", "VALUE", "DREAMER"];

  return (
    <section className="rounded-2xl border border-[#262e54] bg-panel-dark/50 p-4">
      <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
          {/* Equipo search */}
          <div className="flex h-11 w-full items-center gap-2 rounded-full border border-[#262e54] bg-panel-dark px-4 focus-within:border-primary/50 lg:w-[340px]">
            <Search size={16} className="text-text-muted" />
            <input
              value={equipo}
              onChange={(e) => onEquipoChange(e.target.value)}
              placeholder="Buscar equipo…"
              className="h-full w-full bg-transparent text-sm text-text-main outline-none placeholder:text-text-muted/60"
              type="text"
            />
          </div>

          {/* Date range */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex h-11 items-center gap-2 rounded-full border border-[#262e54] bg-panel-dark px-4">
              <Calendar size={16} className="text-text-muted" />
              <input
                value={fechaDesde}
                onChange={(e) => onFechaDesdeChange(e.target.value)}
                className="bg-transparent text-sm text-text-main outline-none"
                type="date"
              />
              <span className="text-xs text-text-muted">→</span>
              <input
                value={fechaHasta}
                onChange={(e) => onFechaHastaChange(e.target.value)}
                className="bg-transparent text-sm text-text-main outline-none"
                type="date"
              />
            </div>

            {/* Page size */}
            <div className="flex h-11 items-center gap-2 rounded-full border border-[#262e54] bg-panel-dark px-4">
              <span className="text-xs font-semibold uppercase tracking-wider text-text-muted">Page size</span>
              <select
                value={pageSize}
                onChange={(e) => onPageSizeChange(Number(e.target.value))}
                className="bg-transparent text-sm text-text-main outline-none"
              >
                {[10, 15, 20, 30, 50].map((n) => (
                  <option key={n} value={n} className="bg-[#0b1020]">
                    {n}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        {/* Category pills + actions */}
        <div className="flex flex-col gap-3 xl:flex-row xl:items-center">
          <div className="flex flex-wrap gap-2">
            {categories.map((c) => {
              const active = category === c;
              return (
                <button
                  key={c}
                  type="button"
                  onClick={() => onCategoryChange(c)}
                  className={`rounded-full border px-3 py-2 text-xs font-bold transition-colors ${
                    active ? catStyles(c) : "border-[#262e54] text-text-muted hover:border-text-muted"
                  }`}
                >
                  {catLabel(c)}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onApply}
              disabled={loading}
              className="h-11 rounded-full bg-primary px-4 text-sm font-bold text-background-dark transition-colors hover:bg-primary-hover disabled:opacity-60"
            >
              Aplicar
            </button>

            <button
              type="button"
              onClick={onClear}
              disabled={loading}
              className="h-11 rounded-full border border-[#262e54] bg-panel-dark px-4 text-sm font-semibold text-text-main transition-colors hover:border-text-muted disabled:opacity-60"
              title="Limpiar filtros"
            >
              <span className="inline-flex items-center gap-2">
                <X size={16} />
                Limpiar
              </span>
            </button>

            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="h-11 rounded-full border border-[#262e54] bg-panel-dark px-4 text-sm font-semibold text-text-main transition-colors hover:border-text-muted disabled:opacity-60"
              title="Refrescar"
            >
              <span className="inline-flex items-center gap-2">
                <RefreshCw size={16} />
                Refrescar
              </span>
            </button>

            <div className="hidden h-8 w-px bg-[#262e54] xl:block" />

            <button
              type="button"
              onClick={onExportCsv}
              className="h-11 rounded-full border border-[#262e54] bg-panel-dark px-4 text-sm font-semibold text-text-main transition-colors hover:border-text-muted"
              title="Exportar CSV"
            >
              <span className="inline-flex items-center gap-2">
                <Download size={16} />
                CSV
              </span>
            </button>
            <button
              type="button"
              onClick={onExportJson}
              className="h-11 rounded-full border border-[#262e54] bg-panel-dark px-4 text-sm font-semibold text-text-main transition-colors hover:border-text-muted"
              title="Exportar JSON"
            >
              <span className="inline-flex items-center gap-2">
                <Download size={16} />
                JSON
              </span>
            </button>
          </div>
        </div>
      </div>

      <div className="mt-3 text-xs text-text-muted">
        Categorías por riesgo (por defecto): <span className="font-semibold text-text-main">Pro</span> ≥ 65% confianza,
        <span className="font-semibold text-text-main"> Valor</span> 50–65%,
        <span className="font-semibold text-text-main"> Soñadoras</span> &lt; 50%.
      </div>
    </section>
  );
};
