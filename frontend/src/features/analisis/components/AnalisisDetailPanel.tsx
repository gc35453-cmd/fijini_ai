import React from "react";
import { Link } from "react-router-dom";
import { ExternalLink, Trash2 } from "lucide-react";
import type { AnalisisDetailVM, AnalisisRowVM } from "../viewModels";
import { initials, pct } from "../viewModels";

interface AnalisisDetailPanelProps {
  row: AnalisisRowVM | null;
  detail: AnalisisDetailVM | null;
  loading?: boolean;
  onDelete: (id: number) => void;
}

const Pill: React.FC<{ label: string; value: string; accent?: string }> = ({ label, value, accent }) => (
  <div className="rounded-xl border border-[#262e54] bg-background-dark/20 p-4">
    <p className="text-xs text-text-muted">{label}</p>
    <p className={`mt-1 text-lg font-bold ${accent ?? "text-text-main"}`}>{value}</p>
  </div>
);

export const AnalisisDetailPanel: React.FC<AnalisisDetailPanelProps> = ({ row, detail, loading, onDelete }) => {
  const id = row?.id ?? detail?.id ?? null;

  return (
    <aside className="w-full lg:w-[420px] shrink-0 rounded-2xl border border-[#262e54] bg-panel-dark shadow-2xl shadow-black sticky top-0 overflow-hidden">
      <div className="bg-background-dark/40 p-6 border-b border-[#262e54]">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-bold uppercase tracking-widest text-text-muted">Análisis</p>
            <h3 className="mt-1 text-lg font-bold text-text-main">{id ? `#${id}` : "Selecciona un análisis"}</h3>
          </div>
          {id ? (
            <div className="flex items-center gap-2">
              <Link
                to={`/analisis/${id}`}
                className="inline-flex items-center gap-2 rounded-full bg-primary px-4 py-2 text-sm font-bold text-background-dark hover:bg-primary-hover transition-colors"
                title="Abrir detalle"
              >
                <ExternalLink size={16} />
                Ver
              </Link>
              <button
                type="button"
                onClick={() => onDelete(id)}
                className="inline-flex items-center gap-2 rounded-full border border-[#262e54] bg-panel-dark px-4 py-2 text-sm font-semibold text-text-main hover:border-text-muted transition-colors"
                title="Eliminar"
              >
                <Trash2 size={16} className="text-accent-red" />
                Borrar
              </button>
            </div>
          ) : null}
        </div>

        {row ? (
          <div className="mt-6 flex items-center justify-between">
            <div className="flex flex-col items-center gap-2 w-28">
              <div className="h-14 w-14 rounded-full border border-[#262e54] bg-black/10 flex items-center justify-center text-text-main font-black">
                {initials(row.local)}
              </div>
              <span className="text-text-main text-sm font-bold text-center leading-tight">{row.local}</span>
            </div>

            <div className="flex flex-col items-center gap-1">
              <span className="text-2xl font-black tracking-widest text-text-main">VS</span>
              <span className="text-xs text-text-muted">{detail?.liga ?? "—"}</span>
            </div>

            <div className="flex flex-col items-center gap-2 w-28">
              <div className="h-14 w-14 rounded-full border border-[#262e54] bg-black/10 flex items-center justify-center text-text-main font-black">
                {initials(row.visitante)}
              </div>
              <span className="text-text-main text-sm font-bold text-center leading-tight">{row.visitante}</span>
            </div>
          </div>
        ) : (
          <p className="mt-4 text-sm text-text-muted">Seleccioná una fila para ver el detalle.</p>
        )}
      </div>

      <div className="p-6 flex flex-col gap-6 overflow-y-auto">
        {loading ? (
          <div className="text-sm text-text-muted">Cargando detalle…</div>
        ) : !detail ? (
          <div className="text-sm text-text-muted">
            {row ? "No hay detalle disponible aún (probá abrir el detalle)." : ""}
          </div>
        ) : (
          <>
            <div>
              <div className="flex items-end justify-between">
                <span className="text-sm font-medium text-text-muted">Probabilidades (1X2)</span>
                <span className="text-sm font-bold text-primary">{pct(detail.confianza01, 0)} conf.</span>
              </div>

              <div className="mt-3 flex h-12 w-full gap-1 overflow-hidden rounded-lg">
                <div
                  className="relative flex h-full items-center justify-center bg-primary"
                  style={{ width: `${detail.probLocal01 * 100}%` }}
                >
                  <span className="z-10 text-[10px] font-bold text-background-dark">LOCAL</span>
                </div>
                <div
                  className="relative flex h-full items-center justify-center bg-white/20"
                  style={{ width: `${detail.probEmpate01 * 100}%` }}
                >
                  <span className="text-[10px] font-bold text-text-main">EMP</span>
                </div>
                <div
                  className="relative flex h-full items-center justify-center bg-white/10"
                  style={{ width: `${detail.probVisitante01 * 100}%` }}
                >
                  <span className="text-[10px] font-bold text-text-muted">VIS</span>
                </div>
              </div>

              <div className="mt-2 flex justify-between px-1 text-xs text-text-muted">
                <span>{pct(detail.probLocal01, 1)}</span>
                <span>{pct(detail.probEmpate01, 1)}</span>
                <span>{pct(detail.probVisitante01, 1)}</span>
              </div>

              <div className="mt-4 rounded-xl border border-primary/20 bg-primary/5 p-4">
                <p className="text-sm font-medium text-text-main">{detail.recomendacion}</p>
                <p className="mt-2 text-xs text-text-muted">Partido: {detail.fechaPartido}</p>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <Pill label="Kelly stake" value={pct(detail.kellyStake01, 2)} accent="text-accent-amber" />
              <Pill label="Liga" value={detail.liga} />
            </div>

            {row ? (
              <div className="grid grid-cols-2 gap-4">
                <Pill label="Fecha análisis" value={`${row.date} ${row.time}`} />
                <Pill label="Categoría" value={row.category} accent="text-primary" />
              </div>
            ) : null}
          </>
        )}
      </div>
    </aside>
  );
};
