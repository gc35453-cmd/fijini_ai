import React from "react";
import { X, ExternalLink } from "lucide-react";
import type { MatchVM } from "../viewModels";
import { formatTime } from "../viewModels";

interface DetailPanelProps {
  match: MatchVM | null;
  onClose: () => void;
  onOpenDetalle: (id: number) => void;
  isMobile?: boolean;
}

function prettyKickoff(match: MatchVM): string {
  if (!match.kickoff) return "—";
  return `${match.kickoff.toLocaleDateString()} ${formatTime(match.kickoff)}`;
}

export const DetailPanel: React.FC<DetailPanelProps> = ({ match, onClose, onOpenDetalle, isMobile }) => {
  if (!match) {
    return (
      <div className="h-full border-l border-[#1e2538] bg-background-dark/70 flex items-center justify-center text-text-muted">
        Seleccioná un partido
      </div>
    );
  }

  const localKeys = match.raw.stats_local ? Object.keys(match.raw.stats_local) : [];
  const visitanteKeys = match.raw.stats_visitante ? Object.keys(match.raw.stats_visitante) : [];

  return (
    <div className={["h-full border-l border-[#1e2538] bg-background-dark/70", isMobile ? "rounded-2xl border border-[#262e54]" : ""].join(" ")}>
      <div className="p-5 flex items-start justify-between gap-3 border-b border-[#1e2538]">
        <div className="min-w-0">
          <div className="text-xs text-text-muted">{match.league}</div>
          <div className="text-white font-bold text-lg truncate">
            {match.homeTeam.name} <span className="text-text-muted font-normal">vs</span> {match.awayTeam.name}
          </div>
          <div className="mt-2 text-xs text-text-muted">
            Inicio: <span className="text-white">{prettyKickoff(match)}</span>
          </div>
          <div className="mt-1 text-xs text-text-muted">
            Match ID: <span className="font-mono text-white">{match.raw.match_id ?? match.id}</span>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="w-9 h-9 rounded-xl grid place-items-center bg-white/10 text-text-muted hover:text-white transition-colors"
          aria-label="Cerrar"
        >
          <X size={18} />
        </button>
      </div>

      <div className="p-5 space-y-5">
        <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4">
          <div className="text-xs text-text-muted uppercase tracking-wider">Acciones</div>
          <div className="mt-3 flex flex-col gap-2">
            <button
              type="button"
              onClick={() => onOpenDetalle(match.id)}
              className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-primary hover:bg-primary-hover text-black text-sm font-bold transition-colors"
            >
              <ExternalLink size={16} />
              Abrir detalle / Analizar
            </button>

            <div className="text-[11px] text-text-muted">
              El análisis se ejecuta desde la pantalla de detalle del partido.
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4">
          <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4">
            <div className="text-xs text-text-muted uppercase tracking-wider">Stats Local</div>
            {localKeys.length === 0 ? (
              <div className="mt-2 text-sm text-text-muted">No hay stats guardadas.</div>
            ) : (
              <div className="mt-3 grid grid-cols-2 gap-2">
                {localKeys.slice(0, 8).map((k) => (
                  <div key={k} className="text-xs text-white/90 truncate">
                    <span className="text-text-muted">{k}:</span>{" "}
                    <span className="font-mono">
                      {String(match.raw.stats_local?.[k] ?? "—")}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4">
            <div className="text-xs text-text-muted uppercase tracking-wider">Stats Visitante</div>
            {visitanteKeys.length === 0 ? (
              <div className="mt-2 text-sm text-text-muted">No hay stats guardadas.</div>
            ) : (
              <div className="mt-3 grid grid-cols-2 gap-2">
                {visitanteKeys.slice(0, 8).map((k) => (
                  <div key={k} className="text-xs text-white/90 truncate">
                    <span className="text-text-muted">{k}:</span>{" "}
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
