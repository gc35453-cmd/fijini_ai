import React, { useEffect, useMemo, useState } from "react";
import { TrendingUp, TrendingDown, Minus, Loader2, AlertTriangle, ShieldOff } from "lucide-react";
import {
  papertradePerformance,
  papertradeListBets,
  papertradeBankroll,
  type PapertradePerformanceResponse,
  type PapertradeBetRow,
  type BankrollResponse,
} from "../../../api/papertrade";

const MARKET_NAMES: Record<number, string> = {
  1: "1X2",
  5: "Total goles 2.5",
  8: "Ambos marcan",
  10: "Doble Chance",
  31: "Asian Handicap",
  45: "Corners",
  80: "Tarjetas",
};

// ---------------------------------------------------------------------------
// P&L SVG chart (pure SVG, no external dep)
// ---------------------------------------------------------------------------

function PLChart({ bets }: { bets: PapertradeBetRow[] }) {
  if (bets.length < 2) return null;

  const sorted = [...bets].sort(
    (a, b) => (a.settled_at_utc ?? "").localeCompare(b.settled_at_utc ?? ""),
  );

  const cumulative: number[] = [];
  let sum = 0;
  for (const bet of sorted) {
    sum += bet.roi ?? 0;
    cumulative.push(sum);
  }

  const minVal = Math.min(0, ...cumulative);
  const maxVal = Math.max(0, ...cumulative);
  const range = maxVal - minVal || 1;

  const w = 700;
  const h = 200;
  const pad = { top: 20, right: 16, bottom: 24, left: 40 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  const toX = (i: number) => pad.left + (i / (cumulative.length - 1)) * plotW;
  const toY = (v: number) => pad.top + plotH - ((v - minVal) / range) * plotH;

  const points = cumulative.map((val, i) => `${toX(i)},${toY(val)}`).join(" ");
  const zeroY = toY(0);

  // Gradient area
  const areaPoints = [
    `${toX(0)},${zeroY}`,
    ...cumulative.map((val, i) => `${toX(i)},${toY(val)}`),
    `${toX(cumulative.length - 1)},${zeroY}`,
  ].join(" ");

  const finalValue = cumulative[cumulative.length - 1];
  const isPositive = finalValue >= 0;

  return (
    <div className="panel-base rounded-[24px] p-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          P&L Acumulado
        </h3>
        <span
          className={`font-mono text-sm font-bold ${isPositive ? "text-emerald-400" : "text-red-400"}`}
        >
          {isPositive ? "+" : ""}
          {finalValue.toFixed(2)}u
        </span>
      </div>

      <svg viewBox={`0 0 ${w} ${h}`} className="w-full" preserveAspectRatio="xMidYMid meet">
        <defs>
          <linearGradient id="plGrad" x1="0" y1="0" x2="0" y2="1">
            <stop
              offset="0%"
              stopColor={isPositive ? "rgb(52,211,153)" : "rgb(248,113,113)"}
              stopOpacity="0.15"
            />
            <stop
              offset="100%"
              stopColor={isPositive ? "rgb(52,211,153)" : "rgb(248,113,113)"}
              stopOpacity="0.01"
            />
          </linearGradient>
        </defs>

        {/* Zero line */}
        <line
          x1={pad.left}
          y1={zeroY}
          x2={w - pad.right}
          y2={zeroY}
          stroke="currentColor"
          strokeOpacity="0.08"
          strokeDasharray="4"
        />

        {/* Area fill */}
        <polygon fill="url(#plGrad)" points={areaPoints} />

        {/* Line */}
        <polyline
          fill="none"
          stroke={isPositive ? "rgb(52,211,153)" : "rgb(248,113,113)"}
          strokeWidth="2"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={points}
        />

        {/* Labels */}
        <text x={pad.left - 4} y={pad.top + 4} fontSize="9" fill="currentColor" fillOpacity="0.3" textAnchor="end">
          {maxVal >= 0 ? "+" : ""}
          {maxVal.toFixed(1)}
        </text>
        <text x={pad.left - 4} y={h - pad.bottom} fontSize="9" fill="currentColor" fillOpacity="0.3" textAnchor="end">
          {minVal >= 0 ? "+" : ""}
          {minVal.toFixed(1)}
        </text>
        <text
          x={w - pad.right}
          y={h - 4}
          fontSize="9"
          fill="currentColor"
          fillOpacity="0.25"
          textAnchor="end"
        >
          {cumulative.length} apuestas
        </text>
      </svg>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Bankroll growth SVG chart
// ---------------------------------------------------------------------------

function BankrollChart({ data }: { data: BankrollResponse }) {
  const { growth_curve, bankroll } = data;
  if (growth_curve.length < 2) return null;

  const values = growth_curve.map((p) => p.balance);
  const minVal = Math.min(...values) * 0.95;
  const maxVal = Math.max(...values, bankroll.target_eur) * 1.05;
  const range = maxVal - minVal || 1;

  const w = 700;
  const h = 200;
  const pad = { top: 20, right: 16, bottom: 24, left: 48 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  const toX = (i: number) => pad.left + (i / (values.length - 1)) * plotW;
  const toY = (v: number) => pad.top + plotH - ((v - minVal) / range) * plotH;

  const points = values.map((val, i) => `${toX(i)},${toY(val)}`).join(" ");
  const targetY = toY(bankroll.target_eur);

  const areaPoints = [
    `${toX(0)},${toY(minVal)}`,
    ...values.map((val, i) => `${toX(i)},${toY(val)}`),
    `${toX(values.length - 1)},${toY(minVal)}`,
  ].join(" ");

  return (
    <div className="panel-base rounded-[24px] p-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          Crecimiento del Bankroll
        </h3>
        <span className="font-mono text-sm font-bold text-emerald-400">
          €{bankroll.current_eur.toFixed(2)}
        </span>
      </div>

      <svg viewBox={`0 0 ${w} ${h}`} className="w-full" preserveAspectRatio="xMidYMid meet">
        <defs>
          <linearGradient id="bankrollGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="rgb(52,211,153)" stopOpacity="0.15" />
            <stop offset="100%" stopColor="rgb(52,211,153)" stopOpacity="0.01" />
          </linearGradient>
        </defs>

        {/* Target line */}
        {targetY >= pad.top && targetY <= h - pad.bottom && (
          <>
            <line
              x1={pad.left}
              y1={targetY}
              x2={w - pad.right}
              y2={targetY}
              stroke="rgb(250,204,21)"
              strokeOpacity="0.35"
              strokeDasharray="6 3"
            />
            <text
              x={w - pad.right + 4}
              y={targetY + 3}
              fontSize="8"
              fill="rgb(250,204,21)"
              fillOpacity="0.5"
              textAnchor="start"
            >
              €{bankroll.target_eur}
            </text>
          </>
        )}

        <polygon fill="url(#bankrollGrad)" points={areaPoints} />

        <polyline
          fill="none"
          stroke="rgb(52,211,153)"
          strokeWidth="2"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={points}
        />

        <text x={pad.left - 4} y={pad.top + 4} fontSize="9" fill="currentColor" fillOpacity="0.3" textAnchor="end">
          €{maxVal.toFixed(0)}
        </text>
        <text x={pad.left - 4} y={h - pad.bottom} fontSize="9" fill="currentColor" fillOpacity="0.3" textAnchor="end">
          €{minVal.toFixed(0)}
        </text>
        <text x={w - pad.right} y={h - 4} fontSize="9" fill="currentColor" fillOpacity="0.25" textAnchor="end">
          {growth_curve.length} eventos
        </text>
      </svg>

      {/* Progress bar */}
      <div className="mt-3">
        <div className="mb-1 flex items-center justify-between text-[10px] text-muted-foreground/50">
          <span>€{bankroll.initial_eur}</span>
          <span>Meta: €{bankroll.target_eur}</span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/5">
          <div
            className="h-full rounded-full bg-emerald-500/60 transition-all duration-700"
            style={{ width: `${Math.min(100, Math.max(0, bankroll.progress_pct))}%` }}
          />
        </div>
        <div className="mt-1 text-center text-[10px] font-mono text-muted-foreground/40">
          {bankroll.progress_pct.toFixed(1)}% completado
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// OverviewTab
// ---------------------------------------------------------------------------

export const OverviewTab: React.FC = () => {
  const [perf, setPerf] = useState<PapertradePerformanceResponse | null>(null);
  const [settledBets, setSettledBets] = useState<PapertradeBetRow[]>([]);
  const [bankrollData, setBankrollData] = useState<BankrollResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      papertradePerformance(),
      papertradeListBets({ result: "win", limit: 500 }),
      papertradeListBets({ result: "loss", limit: 500 }),
      papertradeBankroll().catch(() => null),
    ])
      .then(([perfRes, winsRes, lossesRes, bankrollRes]) => {
        setPerf(perfRes);
        setSettledBets([...winsRes.items, ...lossesRes.items]);
        setBankrollData(bankrollRes);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-16">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground/30" />
      </div>
    );
  }

  if (!perf || perf.overall.total_bets === 0) {
    return (
      <div className="py-12 text-center">
        <TrendingUp className="mx-auto mb-3 h-7 w-7 text-muted-foreground/15" />
        <p className="text-sm font-medium text-muted-foreground/60">
          Se necesitan al menos 30 apuestas liquidadas para una lectura estable.
        </p>
      </div>
    );
  }

  const o = perf.overall;
  const b = bankrollData?.bankroll;

  const heroMetrics = [
    ...(b
      ? [
          {
            label: "Bankroll" as const,
            value: `€${b.current_eur.toFixed(2)}`,
            trend: (b.return_pct > 0 ? "up" : b.return_pct < 0 ? "down" : "neutral") as "up" | "down" | "neutral",
            accent: b.return_pct >= 0 ? "text-emerald-400" : "text-red-400",
          },
        ]
      : []),
    {
      label: "ROI neto",
      value: `${o.roi_sum >= 0 ? "+" : ""}${o.roi_sum.toFixed(2)}u`,
      trend: o.roi_sum > 0 ? "up" : o.roi_sum < 0 ? "down" : ("neutral" as const),
      accent: o.roi_sum >= 0 ? "text-emerald-400" : "text-red-400",
    },
    {
      label: "CLV Medio",
      value: o.avg_clv !== 0 ? `${(o.avg_clv * 100).toFixed(2)}%` : "\u2014",
      trend: o.avg_clv > 0 ? "up" : o.avg_clv < 0 ? "down" : ("neutral" as const),
      accent: o.avg_clv > 0 ? "text-emerald-400" : o.avg_clv < 0 ? "text-red-400" : "text-amber-400",
    },
    {
      label: "Cierre ganado",
      value: o.beat_close_rate > 0 ? `${(o.beat_close_rate * 100).toFixed(1)}%` : "\u2014",
      trend: o.beat_close_rate > 0.5 ? "up" : ("neutral" as const),
      accent: "text-cyan-400",
    },
    {
      label: "Acierto",
      value: o.winrate > 0 ? `${(o.winrate * 100).toFixed(1)}%` : "\u2014",
      trend: o.winrate > 0.5 ? "up" : ("neutral" as const),
      accent: "text-amber-400",
    },
  ] as const;

  return (
    <div className="space-y-5">
      {/* Hero metrics */}
      {/* Ruin / Drawdown warnings */}
      {b?.is_ruined && (
        <div className="flex items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/5 px-4 py-3">
          <ShieldOff className="h-4 w-4 text-red-400" />
          <span className="text-sm font-medium text-red-400">
            Bankroll agotado — operaciones pausadas
          </span>
        </div>
      )}
      {b && b.max_drawdown_pct >= 30 && !b.is_ruined && (
        <div className="flex items-center gap-2 rounded-xl border border-amber-500/20 bg-amber-500/5 px-4 py-3">
          <AlertTriangle className="h-4 w-4 text-amber-400" />
          <span className="text-sm font-medium text-amber-400">
            Drawdown {b.max_drawdown_pct.toFixed(1)}% — posible pausa activa
          </span>
        </div>
      )}

      {/* Hero metrics */}
      <div className={`grid grid-cols-2 gap-3 ${b ? "lg:grid-cols-5" : "lg:grid-cols-4"}`}>
        {heroMetrics.map((m) => {
          const TrendIcon =
            m.trend === "up" ? TrendingUp : m.trend === "down" ? TrendingDown : Minus;
          return (
            <div key={m.label} className="panel-base rounded-[22px] p-4">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                  {m.label}
                </span>
                <TrendIcon
                  className={`h-3 w-3 ${
                    m.trend === "up"
                      ? "text-emerald-400"
                      : m.trend === "down"
                        ? "text-red-400"
                        : "text-muted-foreground/30"
                  }`}
                />
              </div>
              <div className={`mt-2 font-mono text-2xl font-bold tracking-tighter ${m.accent}`}>
                {m.value}
              </div>
            </div>
          );
        })}
      </div>

      {/* Bankroll growth chart */}
      {bankrollData && bankrollData.growth_curve.length >= 2 && (
        <BankrollChart data={bankrollData} />
      )}

      {/* P&L chart */}
      <PLChart bets={settledBets} />

      {perf.by_market.length > 0 && (
        <div className="panel-base rounded-[24px] p-5">
          <h3 className="mb-4 text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            Desglose por mercado
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[600px] text-xs">
              <thead>
                <tr className="border-b border-border/20 text-left text-[10px] uppercase tracking-wider text-muted-foreground/40">
                  <th className="pb-2 font-medium">Mercado</th>
                  <th className="pb-2 text-right font-medium">Apuestas</th>
                  <th className="pb-2 text-right font-medium">Liquidadas</th>
                  <th className="pb-2 text-right font-medium">% acierto</th>
                  <th className="pb-2 text-right font-medium">ROI</th>
                  <th className="pb-2 text-right font-medium">CLV medio</th>
                  <th className="pb-2 text-right font-medium">Cierre ganado</th>
                </tr>
              </thead>
              <tbody>
                {perf.by_market.map((m) => (
                  <tr
                    key={m.market_id}
                    className="border-b border-border/10 transition-colors hover:bg-white/[0.01]"
                  >
                    <td className="py-2.5 font-medium text-foreground/80">
                      {MARKET_NAMES[m.market_id] ?? `Mercado ${m.market_id}`}
                    </td>
                    <td className="py-2.5 text-right font-mono text-muted-foreground">
                      {m.total_bets}
                    </td>
                    <td className="py-2.5 text-right font-mono text-muted-foreground">
                      {m.settled}
                    </td>
                    <td className="py-2.5 text-right font-mono text-foreground/70">
                      {m.winrate != null ? `${(m.winrate * 100).toFixed(1)}%` : "\u2014"}
                    </td>
                    <td
                      className={`py-2.5 text-right font-mono font-semibold ${
                        m.roi_sum >= 0 ? "text-emerald-400" : "text-red-400"
                      }`}
                    >
                      {m.roi_sum >= 0 ? "+" : ""}
                      {m.roi_sum.toFixed(2)}
                    </td>
                    <td className="py-2.5 text-right font-mono">
                      {m.avg_clv != null ? (
                        <span className={m.avg_clv > 0 ? "text-emerald-400" : "text-red-400"}>
                          {m.avg_clv > 0 ? "+" : ""}
                          {(m.avg_clv * 100).toFixed(2)}%
                        </span>
                      ) : (
                        <span className="text-muted-foreground/30">\u2014</span>
                      )}
                    </td>
                    <td className="py-2.5 text-right font-mono text-foreground/60">
                      {m.beat_close_rate != null
                        ? `${(m.beat_close_rate * 100).toFixed(1)}%`
                        : "\u2014"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
