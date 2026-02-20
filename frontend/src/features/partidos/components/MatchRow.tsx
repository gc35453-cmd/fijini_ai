import React from "react";
import { Badge } from "../../../components/ui/Badge";
import type { MatchVM } from "../viewModels";

interface MatchRowProps {
  match: MatchVM;
  isSelected: boolean;
  onSelect: () => void;
}

function statusBadge(status: MatchVM["status"]) {
  switch (status) {
    case "LIVE":
      return <Badge color="green">LIVE</Badge>;
    case "ENDED":
      return <Badge color="gray">FT</Badge>;
    default:
      return <Badge color="blue">SCHED</Badge>;
  }
}

export const MatchRow: React.FC<MatchRowProps> = ({ match, isSelected, onSelect }) => {
  return (
    <button
      type="button"
      onClick={onSelect}
      className={[
        "w-full text-left rounded-2xl border transition-colors",
        isSelected ? "border-primary bg-muted" : "border-border bg-secondary hover:bg-muted",
      ].join(" ")}
    >
      <div className="p-4 flex items-center gap-4">
        <div className="w-12 shrink-0 text-center">
          <div className="text-sm font-mono text-foreground">{match.timeDisplay}</div>
          <div className="mt-2">{statusBadge(match.status)}</div>
        </div>

        <div className="flex-1 min-w-0">
          <div className="text-xs text-muted-foreground truncate">{match.league}</div>
          <div className="mt-1 flex items-center gap-3">
            <div className="flex items-center gap-2 min-w-0">
              <span className="w-8 h-8 rounded-full bg-card border border-border grid place-items-center text-foreground text-xs font-bold">
                {match.homeTeam.short}
              </span>
              <span className="text-foreground font-semibold truncate">{match.homeTeam.name}</span>
            </div>

            <span className="text-muted-foreground font-mono text-xs">vs</span>

            <div className="flex items-center gap-2 min-w-0">
              <span className="w-8 h-8 rounded-full bg-card border border-border grid place-items-center text-foreground text-xs font-bold">
                {match.awayTeam.short}
              </span>
              <span className="text-foreground font-semibold truncate">{match.awayTeam.name}</span>
            </div>
          </div>

          <div className="mt-2 text-xs text-muted-foreground">
            ID: <span className="font-mono">{match.raw.match_id ?? match.id}</span>
          </div>
        </div>
      </div>
    </button>
  );
};
