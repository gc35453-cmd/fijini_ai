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
  <div className="rounded-xl border border-border bg-background/20 p-4">
    <p className="text-xs text-muted-foreground">{label}</p>
    <p className={`mt-1 text-lg font-bold ${accent ?? "text-foreground"}`}>{value}</p>
  </div>
);

export const AnalisisDetailPanel: React.FC<AnalisisDetailPanelProps> = ({ row, detail, loading, onDelete }) => {
  const id = row?.id ?? detail?.id ?? null;

  return (
    <aside className="w-full lg:w-[420px] shrink-0 rounded-2xl border border-border bg-muted shadow-2xl shadow-black sticky top-0 overflow-hidden">
      <div className="bg-background/40 p-6 border-b border-border">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-bold uppercase tracking-widest text-muted-foreground">Análisis</p>
            <h3 className="mt-1 text-lg font-bold text-foreground">{id ? `#${id}` : "Selecciona un análisis"}</h3>
          </div>
          {id ? (
            <div className="flex items-center gap-2">
              <Link
                to={`/analisis/${id}`}
                className="inline-flex items-center gap-2 rounded-full bg-primary px-4 py-2 text-sm font-bold text-primary-foreground hover:bg-primary/85 transition-colors"
                title="Abrir detalle"
              >
                <ExternalLink size={16} />
                Ver
              </Link>
              <button
                type="button"
                onClick={() => onDelete(id)}
                className="inline-flex items-center gap-2 rounded-full border border-border bg-muted px-4 py-2 text-sm font-semibold text-foreground hover:border-muted-foreground transition-colors"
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
              <div className="h-14 w-14 rounded-full border border-border bg-black/10 flex items-center justify-center text-foreground font-black">
                {initials(row.local)}
              </div>
              <span className="text-foreground text-sm font-bold text-center leading-tight">{row.local}</span>
            </div>

            <div className="flex flex-col items-center gap-1">
              <span className="text-2xl font-black tracking-widest text-foreground">VS</span>
              <span className="text-xs text-muted-foreground">{detail?.liga ?? "—"}</span>
            </div>

            <div className="flex flex-col items-center gap-2 w-28">
              <div className="h-14 w-14 rounded-full border border-border bg-black/10 flex items-center justify-center text-foreground font-black">
                {initials(row.visitante)}
              </div>
              <span className="text-foreground text-sm font-bold text-center leading-tight">{row.visitante}</span>
            </div>
          </div>
        ) : (
          <p className="mt-4 text-sm text-muted-foreground">Seleccioná una fila para ver el detalle.</p>
        )}
      </div>

      <div className="p-6 flex flex-col gap-6 overflow-y-auto">
        {loading ? (
          <div className="text-sm text-muted-foreground">Cargando detalle…</div>
        ) : !detail ? (
          <div className="text-sm text-muted-foreground">
            {row ? "No hay detalle disponible aún (probá abrir el detalle)." : ""}
          </div>
        ) : (
          <>
            <div>
              <div className="flex items-end justify-between">
                <span className="text-sm font-medium text-muted-foreground">Probabilidades (1X2)</span>
                <span className="text-sm font-bold text-primary">{pct(detail.confianza01, 0)} conf.</span>
              </div>

              <div className="mt-3 flex h-12 w-full gap-1 overflow-hidden rounded-lg">
                <div
                  className="relative flex h-full items-center justify-center bg-primary"
                  style={{ width: `${detail.probLocal01 * 100}%` }}
                >
                  <span className="z-10 text-[10px] font-bold text-primary-foreground">LOCAL</span>
                </div>
                <div
                  className="relative flex h-full items-center justify-center bg-accent"
                  style={{ width: `${detail.probEmpate01 * 100}%` }}
                >
                  <span className="text-[10px] font-bold text-foreground">EMP</span>
                </div>
                <div
                  className="relative flex h-full items-center justify-center bg-muted"
                  style={{ width: `${detail.probVisitante01 * 100}%` }}
                >
                  <span className="text-[10px] font-bold text-muted-foreground">VIS</span>
                </div>
              </div>

              <div className="mt-2 flex justify-between px-1 text-xs text-muted-foreground">
                <span>{pct(detail.probLocal01, 1)}</span>
                <span>{pct(detail.probEmpate01, 1)}</span>
                <span>{pct(detail.probVisitante01, 1)}</span>
              </div>

              <div className="mt-4 rounded-xl border border-primary/20 bg-primary/5 p-4">
                <p className="text-sm font-medium text-foreground">{detail.recomendacion}</p>
                <p className="mt-2 text-xs text-muted-foreground">Partido: {detail.fechaPartido}</p>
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
