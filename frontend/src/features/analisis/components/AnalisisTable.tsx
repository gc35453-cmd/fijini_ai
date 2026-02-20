import React from "react";
import { Eye, Trash2 } from "lucide-react";
import type { AnalisisRowVM, AnalisisCategory } from "../viewModels";

interface AnalisisTableProps {
  rows: AnalisisRowVM[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  onView: (id: number) => void;
  onDelete: (id: number) => void;
  page: number;
  totalPages: number;
  hasPrev: boolean;
  hasNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  loading?: boolean;
}

const badgeStyles = (cat: AnalisisCategory): string => {
  switch (cat) {
    case "PRO":
      return "border-primary/30 text-primary bg-primary/10";
    case "VALUE":
      return "border-accent-amber/30 text-accent-amber bg-accent-amber/10";
    case "DREAMER":
    default:
      return "border-accent-magenta/30 text-accent-magenta bg-accent-magenta/10";
  }
};

export const AnalisisTable: React.FC<AnalisisTableProps> = ({
  rows,
  selectedId,
  onSelect,
  onView,
  onDelete,
  page,
  totalPages,
  hasPrev,
  hasNext,
  onPrev,
  onNext,
  loading,
}) => {
  return (
    <div className="flex-1 w-full rounded-2xl border border-border bg-muted overflow-hidden shadow-lg shadow-black/20 flex flex-col">
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-background/40 border-b border-border text-xs uppercase tracking-wider text-muted-foreground">
              <th className="px-6 py-4 font-semibold whitespace-nowrap">Fecha</th>
              <th className="px-6 py-4 font-semibold">Encuentro</th>
              <th className="px-6 py-4 font-semibold">Recomendación</th>
              <th className="px-6 py-4 font-semibold text-center whitespace-nowrap">Confianza</th>
              <th className="px-6 py-4 font-semibold text-center whitespace-nowrap">Kelly</th>
              <th className="px-6 py-4 font-semibold text-center">Categoría</th>
              <th className="px-6 py-4 font-semibold text-right">Acciones</th>
            </tr>
          </thead>

          <tbody className="divide-y divide-[#262e54] text-sm">
            {loading ? (
              <tr>
                <td colSpan={7} className="px-6 py-8 text-muted-foreground">
                  Cargando historial…
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-6 py-8 text-muted-foreground">
                  No hay análisis para los filtros actuales.
                </td>
              </tr>
            ) : (
              rows.map((r) => {
                const isSelected = selectedId === r.id;
                return (
                  <tr
                    key={r.id}
                    onClick={() => onSelect(r.id)}
                    className={`group cursor-pointer transition-colors border-l-2 ${
                      isSelected
                        ? "bg-primary/5 border-l-primary"
                        : "hover:bg-accent border-l-transparent"
                    }`}
                  >
                    <td className="px-6 py-4 text-muted-foreground whitespace-nowrap">
                      <div className="flex flex-col">
                        <span className="text-foreground font-medium">{r.date}</span>
                        <span className="text-xs">{r.time}</span>
                      </div>
                    </td>

                    <td className="px-6 py-4">
                      <div className="flex flex-col gap-1">
                        <span className="text-foreground font-bold">{r.local}</span>
                        <span className="text-muted-foreground">{r.visitante}</span>
                        <span className="text-xs text-muted-foreground mt-1">ID #{r.id}</span>
                      </div>
                    </td>

                    <td className="px-6 py-4">
                      <div className="flex flex-col gap-1">
                        <span className="text-foreground font-semibold">{r.recomendacion}</span>
                        <span className="text-xs text-muted-foreground">Prob. (obj): {Math.round(r.confianza01 * 100)}%</span>
                      </div>
                    </td>

                    <td className="px-6 py-4 text-center whitespace-nowrap">
                      <span className="inline-flex items-center justify-center rounded-full border border-border bg-black/10 px-3 py-1 text-xs font-bold text-foreground">
                        {(r.confianza01 * 100).toFixed(0)}%
                      </span>
                    </td>

                    <td className="px-6 py-4 text-center whitespace-nowrap">
                      <span className="font-mono text-xs text-foreground">
                        {r.kellyStake == null ? "—" : `${(Number(r.kellyStake) * 100).toFixed(2)}%`}
                      </span>
                    </td>

                    <td className="px-6 py-4 text-center whitespace-nowrap">
                      <span
                        className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-bold ${badgeStyles(
                          r.category,
                        )}`}
                      >
                        {r.category}
                      </span>
                    </td>

                    <td className="px-6 py-4 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          className="rounded-full p-2 text-muted-foreground hover:text-primary hover:bg-accent transition-colors"
                          title="Ver detalle"
                          onClick={() => onView(r.id)}
                        >
                          <Eye size={18} />
                        </button>
                        <button
                          type="button"
                          className="rounded-full p-2 text-muted-foreground hover:text-accent-red hover:bg-accent transition-colors"
                          title="Eliminar"
                          onClick={() => onDelete(r.id)}
                        >
                          <Trash2 size={18} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-auto border-t border-border p-3 flex items-center justify-between gap-3">
        <button
          type="button"
          disabled={!hasPrev || loading}
          onClick={onPrev}
          className="text-sm text-muted-foreground hover:text-foreground disabled:opacity-50"
        >
          Previous
        </button>
        <div className="text-xs text-muted-foreground">
          Página <span className="text-foreground font-semibold">{page}</span> de{" "}
          <span className="text-foreground font-semibold">{Math.max(1, totalPages)}</span>
        </div>
        <button
          type="button"
          disabled={!hasNext || loading}
          onClick={onNext}
          className="text-sm text-muted-foreground hover:text-foreground disabled:opacity-50"
        >
          Next
        </button>
      </div>
    </div>
  );
};
