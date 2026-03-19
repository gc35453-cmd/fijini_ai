import React from "react";
import type { PapertradeBetRow } from "../../../api/papertrade";

const LEAGUE_LABELS: Record<number, string> = {
  78: "Bundesliga",
  39: "Premier League",
  140: "La Liga",
  135: "Serie A",
  88: "Eredivisie",
};

function confidenceBadge(edge: number): { label: string; color: string } {
  if (edge >= 15) return { label: "Alta", color: "bg-primary/20 text-primary border-primary/40 animate-pulse-glow" };
  if (edge >= 8) return { label: "Media", color: "bg-accent-amber/20 text-accent-amber border-accent-amber/40" };
  return { label: "Baja", color: "bg-muted text-muted-foreground border-border" };
}

interface PickCardProps {
  bet: PapertradeBetRow;
  onClick?: () => void;
  isSelected?: boolean;
}

export const PickCard: React.FC<PickCardProps> = ({ bet, onClick, isSelected }) => {
  const matchName = bet.home_team && bet.away_team
    ? `${bet.home_team} vs ${bet.away_team}`
    : `Fixture #${bet.fixture_id}`;

  const leagueLabel = bet.league_id ? LEAGUE_LABELS[bet.league_id] ?? `Liga ${bet.league_id}` : "";
  const modelProb = bet.fair_odds ? Math.round(100 / bet.fair_odds) : null;
  const edgePct = bet.edge != null ? (bet.edge * 100).toFixed(1) : null;
  const kellyPct = bet.stake != null ? (bet.stake * 100).toFixed(1) : null;
  const badge = edgePct != null ? confidenceBadge(parseFloat(edgePct)) : null;

  return (
    <div 
      onClick={onClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') onClick?.(); }}
      className={`rounded-xl border shadow-xl p-5 space-y-4 transition-all cursor-pointer ${
        isSelected 
          ? "border-primary/50 bg-primary/5 shadow-[0_0_20px_hsl(var(--primary)/0.15)] ring-1 ring-primary/30" 
          : "border-border bg-card hover:border-primary/30 hover:bg-white/5"
      }`}
    >
      {/* Header: match + league */}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-base font-bold text-foreground truncate">{matchName}</h3>
          {leagueLabel && (
            <span className="text-xs text-muted-foreground">{leagueLabel}</span>
          )}
        </div>
        {badge && (
          <span className={`shrink-0 px-2 py-1 rounded-full text-[11px] font-bold border ${badge.color}`}>
            {badge.label}
          </span>
        )}
      </div>

      {/* Market + Selection */}
      <div className="flex items-center gap-2">
        <span className="px-2 py-1 rounded-lg bg-secondary border border-border text-xs font-medium text-foreground">
          {bet.market_name}
        </span>
        <span className="text-sm font-bold text-primary">{bet.selection}</span>
      </div>

      {/* Stats grid */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {modelProb != null && (
          <div className="bg-secondary rounded-lg p-3 border border-border">
            <p className="text-[11px] text-muted-foreground uppercase font-semibold">Prob. Modelo</p>
            <p className="text-lg font-bold text-foreground">{modelProb}%</p>
          </div>
        )}
        <div className="bg-secondary rounded-lg p-3 border border-border">
          <p className="text-[11px] text-muted-foreground uppercase font-semibold">Cuota</p>
          <p className="text-lg font-bold text-foreground">{bet.odd_exec.toFixed(2)}</p>
        </div>
        {edgePct != null && (
          <div className="bg-secondary rounded-lg p-3 border border-border">
            <p className="text-[11px] text-muted-foreground uppercase font-semibold">Edge</p>
            <p className="text-lg font-bold text-primary">+{edgePct}%</p>
          </div>
        )}
        {kellyPct != null && (
          <div className="bg-secondary rounded-lg p-3 border border-border">
            <p className="text-[11px] text-muted-foreground uppercase font-semibold">Kelly</p>
            <p className="text-lg font-bold text-foreground">{kellyPct}%</p>
          </div>
        )}
      </div>

      {/* Kickoff */}
      {bet.kickoff_utc && (
        <p className="text-xs text-muted-foreground">
          Inicio: {new Date(bet.kickoff_utc).toLocaleString()}
        </p>
      )}
    </div>
  );
};
