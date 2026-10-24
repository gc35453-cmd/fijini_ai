import React, { useCallback, useEffect, useState } from "react";
import { Loader2, ChevronLeft, ChevronRight } from "lucide-react";
import { papertradeListBets, type PapertradeBetRow, type PapertradeListParams } from "../../../api/papertrade";

const LEAGUE_SHORT: Record<number, string> = {
  78: "BUN",
  39: "EPL",
  140: "LAL",
  135: "SER",
  88: "ERE",
};

const MARKET_FILTERS = [
  { id: undefined as number | undefined, label: "Todos" },
  { id: 1, label: "1X2" },
  { id: 5, label: "Totales" },
  { id: 8, label: "BTTS" },
  { id: 10, label: "Doble Chance" },
  { id: 31, label: "Asian Handicap" },
  { id: 45, label: "Corners" },
  { id: 80, label: "Tarjetas" },
];

const RESULT_FILTERS = [
  { id: undefined as PapertradeListParams["result"], label: "Todos" },
  { id: "win" as const, label: "Ganadas" },
  { id: "loss" as const, label: "Perdidas" },
  { id: "pending" as const, label: "Pendientes" },
];

const PAGE_SIZE = 50;

function resultBadge(result: number | null) {
  if (result === null) {
    return (
      <span className="inline-block rounded bg-amber-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-400">
        PEND.
      </span>
    );
  }
  if (result > 0) {
    return (
      <span className="inline-block rounded bg-emerald-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-400">
        GAN.
      </span>
    );
  }
  return (
    <span className="inline-block rounded bg-red-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-red-400">
      PER.
    </span>
  );
}

export const BetHistoryTab: React.FC = () => {
  const [bets, setBets] = useState<PapertradeBetRow[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(0);
  const [marketFilter, setMarketFilter] = useState<number | undefined>(undefined);
  const [resultFilter, setResultFilter] = useState<PapertradeListParams["result"]>(undefined);

  const fetchBets = useCallback(async () => {
    setLoading(true);
    try {
      const res = await papertradeListBets({
        market_id: marketFilter,
        result: resultFilter,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      });
      setBets(res.items);
      setTotalCount(res.count);
    } catch {
      // silent
    } finally {
      setLoading(false);
    }
  }, [marketFilter, resultFilter, page]);

  useEffect(() => {
    void fetchBets();
  }, [fetchBets]);

  // Reset page when filters change
  useEffect(() => {
    setPage(0);
  }, [marketFilter, resultFilter]);

  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-1">
          {MARKET_FILTERS.map((f) => (
            <button
              key={f.label}
              type="button"
              onClick={() => setMarketFilter(f.id)}
              className={`rounded-lg border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider transition ${
                marketFilter === f.id
                  ? "border-primary/30 bg-primary/10 text-primary"
                  : "border-border/20 bg-white/[0.01] text-muted-foreground/40 hover:text-muted-foreground"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div className="h-4 w-px bg-border/20" />

        <div className="flex gap-1">
          {RESULT_FILTERS.map((f) => (
            <button
              key={f.label}
              type="button"
              onClick={() => setResultFilter(f.id)}
              className={`rounded-lg border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider transition ${
                resultFilter === f.id
                  ? "border-primary/30 bg-primary/10 text-primary"
                  : "border-border/20 bg-white/[0.01] text-muted-foreground/40 hover:text-muted-foreground"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div className="flex-1" />

        <span className="text-[10px] text-muted-foreground/40">
          <span className="font-mono">{totalCount}</span> apuestas
        </span>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-4 w-4 animate-spin text-muted-foreground/30" />
        </div>
      ) : bets.length === 0 ? (
        <div className="py-10 text-center text-xs text-muted-foreground/40">
          No hay apuestas registradas con estos filtros.
        </div>
      ) : (
        <div className="panel-base overflow-x-auto rounded-[24px] p-4">
          <table className="w-full min-w-[750px] text-xs">
            <thead>
              <tr className="border-b border-border/20 text-left text-[10px] uppercase tracking-wider text-muted-foreground/40">
                <th className="pb-2 pr-3 font-medium">Fecha</th>
                <th className="pb-2 pr-3 font-medium">Fixture</th>
                <th className="pb-2 pr-3 font-medium">Liga</th>
                <th className="pb-2 pr-3 font-medium">Mercado</th>
                <th className="pb-2 pr-3 text-right font-medium">Cuota</th>
                <th className="pb-2 pr-3 text-right font-medium">Ventaja</th>
                <th className="pb-2 pr-3 text-right font-medium">Stake</th>
                <th className="pb-2 pr-3 text-right font-medium">ROI</th>
                <th className="pb-2 pr-3 text-right font-medium">CLV</th>
                <th className="pb-2 text-right font-medium">Estado</th>
              </tr>
            </thead>
            <tbody>
                {bets.map((bet) => {
                  const fixture =
                    bet.home_team && bet.away_team
                      ? `${bet.home_team} vs ${bet.away_team}`
                      : `#${bet.fixture_id}`;
                  const league = bet.league_id
                    ? LEAGUE_SHORT[bet.league_id] ?? `${bet.league_id}`
                  : "\u2014";

                return (
                  <tr
                    key={bet.id}
                    className="border-b border-border/10 transition-colors hover:bg-white/[0.01]"
                  >
                    <td className="py-2.5 pr-3 font-mono text-[10px] text-muted-foreground/50">
                      {bet.snapshot_date}
                    </td>
                    <td className="max-w-[180px] truncate py-2.5 pr-3 font-medium text-foreground/80">
                      {fixture}
                    </td>
                    <td className="py-2.5 pr-3 font-mono text-[10px] text-muted-foreground">
                      {league}
                    </td>
                    <td className="py-2.5 pr-3">
                      <span className="text-muted-foreground">{bet.market_name}</span>
                      <span className="ml-1 text-primary">{bet.selection}</span>
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono text-foreground/70">
                      {bet.odd_exec.toFixed(2)}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono text-emerald-400">
                      {bet.edge != null ? `+${(bet.edge * 100).toFixed(1)}%` : "\u2014"}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono text-foreground/50">
                      {bet.stake != null ? `${(bet.stake * 100).toFixed(1)}%` : "\u2014"}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono">
                      {bet.roi != null ? (
                        <span className={bet.roi >= 0 ? "text-emerald-400" : "text-red-400"}>
                          {bet.roi >= 0 ? "+" : ""}
                          {bet.roi.toFixed(2)}
                        </span>
                      ) : (
                        <span className="text-muted-foreground/20">\u2014</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono">
                      {bet.clv != null ? (
                        <span className={bet.clv > 0 ? "text-emerald-400" : "text-red-400"}>
                          {bet.clv > 0 ? "+" : ""}
                          {(bet.clv * 100).toFixed(1)}%
                        </span>
                      ) : (
                        <span className="text-muted-foreground/20">\u2014</span>
                      )}
                    </td>
                    <td className="py-2.5 text-right">{resultBadge(bet.result)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-3">
          <button
            type="button"
            disabled={page === 0}
            onClick={() => setPage((p) => p - 1)}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-border/20 text-muted-foreground transition hover:text-foreground disabled:opacity-20"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span className="font-mono text-xs text-muted-foreground/50">
            {page + 1} / {totalPages}
          </span>
          <button
            type="button"
            disabled={page >= totalPages - 1}
            onClick={() => setPage((p) => p + 1)}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-border/20 text-muted-foreground transition hover:text-foreground disabled:opacity-20"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  );
};
