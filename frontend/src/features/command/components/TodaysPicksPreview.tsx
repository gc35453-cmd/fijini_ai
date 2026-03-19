import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Crosshair, Loader2 } from "lucide-react";
import {
  papertradeListBets,
  papertradeSummary,
  type PapertradeBetRow,
  type PapertradeSummaryResponse,
} from "../../../api/papertrade";

const LEAGUE_SHORT: Record<number, string> = {
  78: "BUN",
  39: "EPL",
  140: "LAL",
  135: "SER",
  88: "ERE",
};

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

function resultBadge(result: number | null) {
  if (result === null) {
    return (
      <span className="inline-block rounded bg-amber-400/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-400">
        PEND.
      </span>
    );
  }
  if (result > 0) {
    return (
      <span className="inline-block rounded bg-emerald-400/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-400">
        GAN.
      </span>
    );
  }
  return (
    <span className="inline-block rounded bg-red-400/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-red-400">
      PER.
    </span>
  );
}

export const TodaysPicksPreview: React.FC = () => {
  const [bets, setBets] = useState<PapertradeBetRow[]>([]);
  const [summary, setSummary] = useState<PapertradeSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const today = todayISO();
    Promise.all([
      papertradeListBets({ snapshot_date: today, limit: 5 }),
      papertradeSummary(today),
    ])
      .then(([betsRes, summaryRes]) => {
        setBets(betsRes.items);
        setSummary(summaryRes);
      })
      .catch(() => {
        // Silently degrade — non-critical widget
      })
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="panel-analytic rounded-[24px] p-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          Picks de hoy
        </h3>
        {summary && (
          <div className="flex items-center gap-3 text-[10px] text-muted-foreground/60">
            <span>
              <span className="font-mono text-muted-foreground">{summary.total_bets}</span> señales
            </span>
            <span>
              <span className="font-mono text-emerald-400/70">{summary.wins}</span> gan.
            </span>
            <span>
              <span className="font-mono text-red-400/70">{summary.losses}</span> per.
            </span>
            <span>
              <span className="font-mono text-amber-400/70">{summary.pending}</span> pend.
            </span>
          </div>
        )}
      </div>

      {loading && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="h-4 w-4 animate-spin text-muted-foreground/40" />
        </div>
      )}

      {!loading && bets.length === 0 && (
        <div className="py-6 text-center">
          <Crosshair className="mx-auto mb-2 h-5 w-5 text-muted-foreground/20" />
          <p className="text-xs text-muted-foreground/50">
            No hay picks para hoy. Avenor publica señales cuando existe
            cobertura suficiente y una lectura clara del mercado.
          </p>
        </div>
      )}

      {!loading && bets.length > 0 && (
        <>
          {/* Compact table */}
          <div className="-mx-1 overflow-x-auto">
            <table className="w-full min-w-[460px] text-xs">
              <thead>
                <tr className="border-b border-border/30 text-left text-[10px] uppercase tracking-wider text-muted-foreground/50">
                  <th className="pb-2 pl-1 font-medium">Fixture</th>
                  <th className="pb-2 font-medium">Liga</th>
                  <th className="pb-2 font-medium">Mercado</th>
                  <th className="pb-2 text-right font-medium">Cuota</th>
                  <th className="pb-2 text-right font-medium">Ventaja</th>
                  <th className="pb-2 pr-1 text-right font-medium">Estado</th>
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
                      className="border-b border-border/10 transition-colors hover:bg-white/[0.02]"
                    >
                      <td className="max-w-[180px] truncate py-2.5 pl-1 font-medium text-foreground/90">
                        {fixture}
                      </td>
                      <td className="py-2.5 font-mono text-[10px] text-muted-foreground">
                        {league}
                      </td>
                      <td className="py-2.5">
                        <span className="text-muted-foreground">{bet.market_name}</span>
                        <span className="ml-1.5 text-primary">{bet.selection}</span>
                      </td>
                      <td className="py-2.5 text-right font-mono text-foreground/80">
                        {bet.odd_exec.toFixed(2)}
                      </td>
                      <td className="py-2.5 text-right font-mono text-emerald-400">
                        {bet.edge != null ? `+${(bet.edge * 100).toFixed(1)}%` : "\u2014"}
                      </td>
                      <td className="py-2.5 pr-1 text-right">{resultBadge(bet.result)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Footer link */}
          <Link
            to="/app/picks"
            className="mt-3.5 flex items-center justify-center gap-1.5 rounded-xl border border-border/30 py-2 text-xs font-medium text-muted-foreground transition-colors hover:border-primary/30 hover:text-primary"
          >
            Abrir picks
            <ArrowRight className="h-3 w-3" />
          </Link>
        </>
      )}
    </div>
  );
};
