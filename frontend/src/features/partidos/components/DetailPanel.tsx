import React from "react";
import { X, ExternalLink } from "lucide-react";
import type { MatchVM } from "../viewModels";
import { formatTimeUtc } from "../viewModels";

interface DetailPanelProps {
  match: MatchVM | null;
  onClose: () => void;
  onOpenDetalle: (id: number) => void;
  onOpenOportunidades: (match: MatchVM) => void;
  isMobile?: boolean;
}

function prettyKickoff(match: MatchVM): string {
  if (!match.kickoff) return "—";
  return `${match.kickoff.toISOString().slice(0, 10)} ${formatTimeUtc(match.kickoff)} UTC`;
}

export const DetailPanel: React.FC<DetailPanelProps> = ({
  match,
  onClose,
  onOpenDetalle,
  onOpenOportunidades,
  isMobile,
}) => {
  if (!match) {
    return (
      <div className="h-full border-l border-border bg-background/70 flex items-center justify-center text-muted-foreground">
        Seleccioná un partido
      </div>
    );
  }

  const localKeys = match.raw.stats_local ? Object.keys(match.raw.stats_local) : [];
  const visitanteKeys = match.raw.stats_visitante ? Object.keys(match.raw.stats_visitante) : [];

  return (
    <div className={["h-full border-l border-border bg-background/70", isMobile ? "rounded-2xl border border-border" : ""].join(" ")}>
      <div className="p-5 flex items-start justify-between gap-3 border-b border-border">
        <div className="min-w-0">
          <div className="text-xs text-muted-foreground">{match.league}</div>
          <div className="text-foreground font-bold text-lg truncate">
            {match.homeTeam.name} <span className="text-muted-foreground font-normal">vs</span> {match.awayTeam.name}
          </div>
          <div className="mt-2 text-xs text-muted-foreground">
            Inicio: <span className="text-foreground">{prettyKickoff(match)}</span>
          </div>
          <div className="mt-1 text-xs text-muted-foreground">
            Match ID: <span className="font-mono text-foreground">{match.raw.match_id ?? match.id}</span>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="w-9 h-9 rounded-xl grid place-items-center bg-accent text-muted-foreground hover:text-foreground transition-colors"
          aria-label="Cerrar"
        >
          <X size={18} />
        </button>
      </div>

      <div className="p-5 space-y-5">
        <div className="bg-muted border border-border rounded-2xl p-4">
          <div className="text-xs text-muted-foreground uppercase tracking-wider">Acciones</div>
          <div className="mt-3 flex flex-col gap-2">
            <button
              type="button"
              onClick={() => onOpenOportunidades(match)}
              className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-primary hover:bg-primary/85 text-primary-foreground text-sm font-bold transition-colors"
            >
              Ver oportunidades de este partido
            </button>

            <button
              type="button"
              onClick={() => onOpenDetalle(match.id)}
              className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl border border-border bg-secondary hover:bg-secondary/80 text-foreground text-sm font-semibold transition-colors"
            >
              <ExternalLink size={16} />
              Abrir detalle / Analizar
            </button>

            <div className="text-[11px] text-muted-foreground">
              El análisis se ejecuta desde la pantalla de detalle del partido.
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4">
          <div className="bg-muted border border-border rounded-2xl p-4">
            <div className="text-xs text-muted-foreground uppercase tracking-wider">Stats Local</div>
            {localKeys.length === 0 ? (
              <div className="mt-2 text-sm text-muted-foreground">No hay stats guardadas.</div>
            ) : (
              <div className="mt-3 grid grid-cols-2 gap-2">
                {localKeys.slice(0, 8).map((k) => (
                  <div key={k} className="text-xs text-foreground/90 truncate">
                    <span className="text-muted-foreground">{k}:</span>{" "}
                    <span className="font-mono">
                      {String(match.raw.stats_local?.[k] ?? "—")}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-muted border border-border rounded-2xl p-4">
            <div className="text-xs text-muted-foreground uppercase tracking-wider">Stats Visitante</div>
            {visitanteKeys.length === 0 ? (
              <div className="mt-2 text-sm text-muted-foreground">No hay stats guardadas.</div>
            ) : (
              <div className="mt-3 grid grid-cols-2 gap-2">
                {visitanteKeys.slice(0, 8).map((k) => (
                  <div key={k} className="text-xs text-foreground/90 truncate">
                    <span className="text-muted-foreground">{k}:</span>{" "}
                    <span className="font-mono">
                      {String(match.raw.stats_visitante?.[k] ?? "—")}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
