import React, { useCallback, useEffect, useMemo, useState } from "react";
import { TrendingUp } from "lucide-react";
import { papertradeListBets, papertradeSummary } from "../../api/papertrade";
import type { PapertradeBetRow, PapertradeSummaryResponse } from "../../api/papertrade";

function StatCard({ label, value, accent }: { label: string; value: string; accent?: string }) {
  return (
    <div className="bg-card rounded-xl border border-border shadow-xl p-5 card-hover">
      <p className="text-[11px] text-muted-foreground uppercase font-semibold">{label}</p>
      <p className={`mt-1 text-2xl font-bold ${accent ?? "text-foreground"}`}>{value}</p>
    </div>
  );
}

function PLChart({ bets }: { bets: PapertradeBetRow[] }) {
  if (bets.length < 2) return null;

  const sorted = [...bets].sort((a, b) =>
    (a.settled_at_utc ?? "").localeCompare(b.settled_at_utc ?? ""),
  );

  const cumulative: number[] = [];
  let sum = 0;
  for (const bet of sorted) {
    sum += bet.roi ?? 0;
    cumulative.push(sum);
  }

  const minVal = Math.min(...cumulative);
  const maxVal = Math.max(...cumulative);
  const range = maxVal - minVal || 1;

  const w = 600;
  const h = 200;
  const pad = 20;
  const plotW = w - pad * 2;
  const plotH = h - pad * 2;

  const points = cumulative
    .map((val, i) => {
      const x = pad + (i / (cumulative.length - 1)) * plotW;
      const y = pad + plotH - ((val - minVal) / range) * plotH;
      return `${x},${y}`;
    })
    .join(" ");

  const zeroY = pad + plotH - ((0 - minVal) / range) * plotH;

  return (
    <div className="bg-card rounded-xl border border-border shadow-xl p-5 animate-fade-up">
      <p className="text-sm font-bold text-foreground mb-3">P&L Acumulado</p>
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-auto" preserveAspectRatio="xMidYMid meet">
        {/* Zero line */}
        <line x1={pad} y1={zeroY} x2={w - pad} y2={zeroY} stroke="currentColor" strokeOpacity="0.15" strokeDasharray="4" />
        {/* P&L line */}
        <polyline
          fill="none"
          stroke="hsl(var(--primary))"
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={points}
        />
        {/* Labels */}
        <text x={pad} y={pad - 5} fontSize="11" fill="currentColor" fillOpacity="0.5">
          {maxVal >= 0 ? "+" : ""}{maxVal.toFixed(2)}
        </text>
        <text x={pad} y={h - 5} fontSize="11" fill="currentColor" fillOpacity="0.5">
          {minVal >= 0 ? "+" : ""}{minVal.toFixed(2)}
        </text>
        <text x={w - pad} y={h - 5} fontSize="11" fill="currentColor" fillOpacity="0.5" textAnchor="end">
          {cumulative.length} apuestas
        </text>
      </svg>
    </div>
  );
}

export const PerformancePage: React.FC = () => {
  const [summary, setSummary] = useState<PapertradeSummaryResponse | null>(null);
  const [settledBets, setSettledBets] = useState<PapertradeBetRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, winsRes, lossesRes] = await Promise.all([
        papertradeSummary(),
        papertradeListBets({ result: "win", limit: 500 }),
        papertradeListBets({ result: "loss", limit: 500 }),
      ]);
      setSummary(summaryRes);
      const all = [...winsRes.items, ...lossesRes.items].sort(
        (a, b) => (b.settled_at_utc ?? "").localeCompare(a.settled_at_utc ?? ""),
      );
      setSettledBets(all);
    } catch {
      setError("No se pudieron cargar los datos de rendimiento.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchData();
  }, [fetchData]);

  const recentBets = useMemo(() => settledBets.slice(0, 20), [settledBets]);

  return (
    <div className="min-h-full bg-background text-foreground">
      {/* Header */}
      <header className="h-16 border-b border-border bg-background flex items-center px-8 flex-shrink-0">
        <div className="flex items-center gap-2">
          <TrendingUp size={20} className="text-primary" />
          <span className="text-sm font-bold text-foreground">Rendimiento</span>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-6 lg:p-8">
        <div className="max-w-5xl mx-auto space-y-6">
          {error && (
            <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-4 text-sm text-destructive">
              {error}
            </div>
          )}

          {loading && (
            <div className="flex items-center justify-center py-16 text-muted-foreground text-sm">
              Cargando rendimiento...
            </div>
          )}

          {!loading && summary && (
            <>
              {/* KPI cards */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 stagger-children">
                <StatCard
                  label="P&L Total"
                  value={`${summary.roi_sum >= 0 ? "+" : ""}${summary.roi_sum.toFixed(2)}`}
                  accent={summary.roi_sum >= 0 ? "text-primary" : "text-accent-red"}
                />
                <StatCard
                  label="ROI %"
                  value={summary.roi_avg != null ? `${(summary.roi_avg * 100).toFixed(1)}%` : "—"}
                  accent={summary.roi_avg != null && summary.roi_avg >= 0 ? "text-primary" : "text-accent-red"}
                />
                <StatCard
                  label="Win Rate"
                  value={summary.win_rate != null ? `${(summary.win_rate * 100).toFixed(0)}%` : "—"}
                />
                <StatCard
                  label="Total Apuestas"
                  value={`${summary.total_bets}`}
                />
              </div>

              {/* P&L Chart */}
              <PLChart bets={settledBets} />

              {/* Breakdown by market */}
              {summary.breakdown_by_market.length > 0 && (
                <div className="bg-card rounded-xl border border-border shadow-xl p-5 animate-fade-up">
                  <p className="text-sm font-bold text-foreground mb-3">Desglose por Mercado</p>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-left text-[11px] text-muted-foreground uppercase">
                          <th className="pb-2 pr-4">Mercado</th>
                          <th className="pb-2 pr-4">Apuestas</th>
                          <th className="pb-2 pr-4">Ganadas</th>
                          <th className="pb-2 pr-4">Perdidas</th>
                          <th className="pb-2">ROI</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {summary.breakdown_by_market.map((m) => (
                          <tr key={m.market_id}>
                            <td className="py-2 pr-4 font-medium text-foreground">{m.market_name}</td>
                            <td className="py-2 pr-4 text-muted-foreground">{m.n}</td>
                            <td className="py-2 pr-4 text-primary">{m.wins}</td>
                            <td className="py-2 pr-4 text-accent-red">{m.losses}</td>
                            <td className={`py-2 font-bold ${m.roi_sum >= 0 ? "text-primary" : "text-accent-red"}`}>
                              {m.roi_sum >= 0 ? "+" : ""}{m.roi_sum.toFixed(2)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Recent settled bets */}
              {recentBets.length > 0 && (
                <div className="bg-card rounded-xl border border-border shadow-xl p-5 animate-fade-up">
                  <p className="text-sm font-bold text-foreground mb-3">Últimas Apuestas Settled</p>
                  <div className="space-y-2 stagger-children">
                    {recentBets.map((bet) => {
                      const matchName = bet.home_team && bet.away_team
                        ? `${bet.home_team} vs ${bet.away_team}`
                        : `Fixture #${bet.fixture_id}`;
                      const won = bet.result === 1;
                      return (
                        <div
                          key={bet.id}
                          className="flex items-center justify-between py-2 px-3 rounded-lg bg-secondary border border-border"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="text-sm text-foreground font-medium truncate">{matchName}</p>
                            <p className="text-xs text-muted-foreground">
                              {bet.market_name} — {bet.selection}
                            </p>
                          </div>
                          <div className="flex items-center gap-3 shrink-0">
                            <span className="text-sm font-mono text-foreground">{bet.odd_exec.toFixed(2)}</span>
                            <span
                              className={`px-2 py-1 rounded-full text-[11px] font-bold ${
                                won
                                  ? "bg-primary/20 text-primary"
                                  : "bg-accent-red/20 text-accent-red"
                              }`}
                            >
                              {won ? "Ganada" : "Perdida"}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          )}

          {/* No data state */}
          {!loading && !error && summary && summary.total_bets === 0 && (
            <div className="bg-muted border border-border rounded-2xl p-8 text-center space-y-2">
              <TrendingUp size={32} className="mx-auto text-muted-foreground" />
              <p className="text-foreground font-bold">Sin datos de rendimiento</p>
              <p className="text-sm text-muted-foreground">
                Ejecutá el pipeline y acumulá apuestas settled para ver métricas.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
