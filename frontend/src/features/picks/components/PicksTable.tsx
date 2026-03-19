import React from "react";
import { ArrowUpDown } from "lucide-react";
import type { PapertradeBetRow } from "../../../api/papertrade";

const LEAGUE_SHORT: Record<number, string> = {
  78: "BUN",
  39: "EPL",
  140: "LAL",
  135: "SER",
  88: "ERE",
};

function resultBadge(result: number | null) {
  if (result === null) {
    return (
      <span className="inline-block rounded bg-amber-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-400">
        PEND
      </span>
    );
  }
  if (result > 0) {
    return (
      <span className="inline-block rounded bg-emerald-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-400">
        WIN
      </span>
    );
  }
  return (
    <span className="inline-block rounded bg-red-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-red-400">
      LOSS
    </span>
  );
}

type SortField = "fixture" | "league" | "market" | "odds" | "edge" | "stake" | "clv" | "result";
type SortDir = "asc" | "desc";

interface PicksTableProps {
  bets: PapertradeBetRow[];
  selectedId: number | null;
  onSelect: (bet: PapertradeBetRow) => void;
  sort: { field: SortField; dir: SortDir };
  onSort: (field: SortField) => void;
}

function SortHeader({
  label,
  field,
  current,
  onSort,
  align = "left",
}: {
  label: string;
  field: SortField;
  current: { field: SortField; dir: SortDir };
  onSort: (f: SortField) => void;
  align?: "left" | "right";
}) {
  const active = current.field === field;
  return (
    <th
      className={`cursor-pointer select-none pb-2 pr-3 font-medium transition-colors hover:text-muted-foreground ${
        align === "right" ? "text-right" : "text-left"
      } ${active ? "text-primary/80" : ""}`}
      onClick={() => onSort(field)}
    >
      <span className="inline-flex items-center gap-1">
        {label}
        <ArrowUpDown
          className={`h-2.5 w-2.5 ${active ? "text-primary/60" : "text-muted-foreground/30"}`}
        />
      </span>
    </th>
  );
}

export const PicksTable: React.FC<PicksTableProps> = ({
  bets,
  selectedId,
  onSelect,
  sort,
  onSort,
}) => {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[700px] text-xs">
        <thead>
          <tr className="border-b border-border/30 text-[10px] uppercase tracking-wider text-muted-foreground/50">
            <SortHeader label="Fixture" field="fixture" current={sort} onSort={onSort} />
            <SortHeader label="Liga" field="league" current={sort} onSort={onSort} />
            <SortHeader label="Mercado" field="market" current={sort} onSort={onSort} />
            <SortHeader label="Odds" field="odds" current={sort} onSort={onSort} align="right" />
            <SortHeader label="Edge" field="edge" current={sort} onSort={onSort} align="right" />
            <SortHeader label="Stake" field="stake" current={sort} onSort={onSort} align="right" />
            <SortHeader label="CLV" field="clv" current={sort} onSort={onSort} align="right" />
            <SortHeader label="Estado" field="result" current={sort} onSort={onSort} align="right" />
          </tr>
        </thead>
        <tbody>
          {bets.map((bet) => {
            const fixture =
              bet.home_team && bet.away_team
                ? `${bet.home_team} v ${bet.away_team}`
                : `#${bet.fixture_id}`;
            const league = bet.league_id
              ? LEAGUE_SHORT[bet.league_id] ?? `${bet.league_id}`
              : "\u2014";
            const isSelected = bet.id === selectedId;

            return (
              <tr
                key={bet.id}
                onClick={() => onSelect(bet)}
                className={`cursor-pointer border-b transition-colors ${
                  isSelected
                    ? "border-primary/20 bg-primary/[0.04]"
                    : "border-border/10 hover:bg-white/[0.02]"
                }`}
              >
                <td className="max-w-[200px] truncate py-3 pr-3 font-medium text-foreground/90">
                  {fixture}
                </td>
                <td className="py-3 pr-3 font-mono text-[10px] text-muted-foreground">
                  {league}
                </td>
                <td className="py-3 pr-3">
                  <span className="text-muted-foreground">{bet.market_name}</span>
                  <span className="ml-1.5 font-medium text-primary">{bet.selection}</span>
                </td>
                <td className="py-3 pr-3 text-right font-mono text-foreground/80">
                  {bet.odd_exec.toFixed(2)}
                </td>
                <td className="py-3 pr-3 text-right font-mono text-emerald-400">
                  {bet.edge != null ? `+${(bet.edge * 100).toFixed(1)}%` : "\u2014"}
                </td>
                <td className="py-3 pr-3 text-right font-mono text-foreground/60">
                  {bet.stake != null ? `${(bet.stake * 100).toFixed(1)}%` : "\u2014"}
                </td>
                <td className="py-3 pr-3 text-right font-mono">
                  {bet.clv != null ? (
                    <span className={bet.clv > 0 ? "text-emerald-400" : "text-red-400"}>
                      {bet.clv > 0 ? "+" : ""}
                      {(bet.clv * 100).toFixed(1)}%
                    </span>
                  ) : (
                    <span className="text-muted-foreground/30">\u2014</span>
                  )}
                </td>
                <td className="py-3 text-right">{resultBadge(bet.result)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Sort helper — used by PicksPage
// ---------------------------------------------------------------------------

export function sortBets(
  bets: PapertradeBetRow[],
  field: SortField,
  dir: SortDir,
): PapertradeBetRow[] {
  const mul = dir === "asc" ? 1 : -1;
  return [...bets].sort((a, b) => {
    switch (field) {
      case "fixture": {
        const fa = `${a.home_team ?? ""} ${a.away_team ?? ""}`;
        const fb = `${b.home_team ?? ""} ${b.away_team ?? ""}`;
        return fa.localeCompare(fb) * mul;
      }
      case "league":
        return ((a.league_id ?? 0) - (b.league_id ?? 0)) * mul;
      case "market":
        return (a.market_name ?? "").localeCompare(b.market_name ?? "") * mul;
      case "odds":
        return (a.odd_exec - b.odd_exec) * mul;
      case "edge":
        return ((a.edge ?? 0) - (b.edge ?? 0)) * mul;
      case "stake":
        return ((a.stake ?? 0) - (b.stake ?? 0)) * mul;
      case "clv":
        return ((a.clv ?? -999) - (b.clv ?? -999)) * mul;
      case "result": {
        const ra = a.result ?? -2;
        const rb = b.result ?? -2;
        return (ra - rb) * mul;
      }
      default:
        return 0;
    }
  });
}
