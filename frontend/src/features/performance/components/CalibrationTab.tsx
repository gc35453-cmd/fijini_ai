import React, { useEffect, useState } from "react";
import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ReferenceLine,
} from "recharts";
import { Loader2 } from "lucide-react";
import {
  papertradeCalibrationReport,
  type CalibrationReportResponse,
} from "../../../api/papertrade";

const MARKET_NAMES: Record<string, string> = {
  "1": "1X2",
  "5": "Total goles 2.5",
  "8": "Ambos marcan",
  "10": "Doble Chance",
  "31": "Asian Handicap",
  "45": "Corners",
  "80": "Tarjetas",
};

function MetricBadge({
  label,
  value,
  good,
}: {
  label: string;
  value: string;
  good?: boolean;
}) {
  return (
    <div className="panel-base rounded-xl px-4 py-3 text-center">
      <div className="text-[9px] font-semibold uppercase tracking-[0.2em] text-muted-foreground/40">
        {label}
      </div>
      <div
        className={`mt-1.5 font-mono text-lg font-bold ${
          good === true
            ? "text-emerald-400"
            : good === false
              ? "text-red-400"
              : "text-foreground/80"
        }`}
      >
        {value}
      </div>
    </div>
  );
}

function CustomTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-lg border border-border/30 bg-background/95 px-3 py-2 text-xs shadow-lg backdrop-blur">
      <div className="font-semibold text-foreground/90">{d.bucket}</div>
      <div className="mt-1 space-y-0.5 text-muted-foreground">
        <div>
          Predicha: <span className="font-mono text-foreground/70">{d.mean_predicted.toFixed(3)}</span>
        </div>
        <div>
          Observada: <span className="font-mono text-foreground/70">{d.observed_rate.toFixed(3)}</span>
        </div>
        <div>
          Muestras: <span className="font-mono">{d.n}</span>
        </div>
        <div>
          Error: <span className="font-mono text-amber-400">{d.calibration_error.toFixed(4)}</span>
        </div>
      </div>
    </div>
  );
}

export const CalibrationTab: React.FC = () => {
  const [report, setReport] = useState<CalibrationReportResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    papertradeCalibrationReport()
      .then(setReport)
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

  if (!report || report.n_samples === 0) {
    return (
      <div className="py-12 text-center">
        <p className="text-sm font-medium text-muted-foreground/60">
          La calibración requiere apuestas liquidadas con probabilidad registrada.
        </p>
      </div>
    );
  }

  const isBrierGood = report.brier_score != null && report.brier_score < 0.25;
  const isEceGood = report.ece != null && report.ece < 0.05;

  return (
    <div className="space-y-5">
      {/* Global metrics */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricBadge
          label="Brier Score"
          value={report.brier_score != null ? report.brier_score.toFixed(4) : "\u2014"}
          good={isBrierGood}
        />
        <MetricBadge
          label="Log loss"
          value={report.log_loss != null ? report.log_loss.toFixed(4) : "\u2014"}
        />
        <MetricBadge
          label="ECE"
          value={report.ece != null ? report.ece.toFixed(4) : "\u2014"}
          good={isEceGood}
        />
        <MetricBadge label="Muestras" value={`${report.n_samples}`} />
      </div>

      {report.buckets.length > 0 && (
        <div className="panel-base rounded-[24px] p-5">
          <h3 className="mb-4 text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            Diagrama de fiabilidad
          </h3>
          <div className="h-[300px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 20, bottom: 30, left: 10 }}>
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="hsl(var(--border) / 0.12)"
                  vertical={false}
                />
                <XAxis
                  type="number"
                  dataKey="mean_predicted"
                  domain={[0, 1]}
                  tickCount={6}
                  tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 10 }}
                  axisLine={{ stroke: "hsl(var(--border) / 0.2)" }}
                  label={{
                    value: "Probabilidad predicha",
                    position: "insideBottom",
                    offset: -18,
                    fill: "hsl(var(--muted-foreground) / 0.5)",
                    fontSize: 10,
                  }}
                />
                <YAxis
                  type="number"
                  dataKey="observed_rate"
                  domain={[0, 1]}
                  tickCount={6}
                  tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 10 }}
                  axisLine={{ stroke: "hsl(var(--border) / 0.2)" }}
                  label={{
                    value: "Tasa observada",
                    angle: -90,
                    position: "insideLeft",
                    offset: 8,
                    fill: "hsl(var(--muted-foreground) / 0.5)",
                    fontSize: 10,
                  }}
                />
                <ReferenceLine
                  segment={[
                    { x: 0, y: 0 },
                    { x: 1, y: 1 },
                  ]}
                  stroke="hsl(var(--primary) / 0.3)"
                  strokeDasharray="6 4"
                  label=""
                />
                <Tooltip content={<CustomTooltip />} />
                <Scatter
                  data={report.buckets}
                  fill="hsl(var(--primary))"
                  fillOpacity={0.7}
                  stroke="hsl(var(--primary))"
                  strokeWidth={1}
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-2 text-center text-[10px] text-muted-foreground/30">
            Puntos por encima de la diagonal: subconfianza. Por debajo: exceso de confianza.
          </p>
        </div>
      )}

      {Object.keys(report.by_market).length > 0 && (
        <div className="panel-base rounded-[24px] p-5">
          <h3 className="mb-4 text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            Métricas por mercado
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-border/20 text-left text-[10px] uppercase tracking-wider text-muted-foreground/40">
                  <th className="pb-2 font-medium">Mercado</th>
                  <th className="pb-2 text-right font-medium">Muestras</th>
                  <th className="pb-2 text-right font-medium">Brier</th>
                  <th className="pb-2 text-right font-medium">Log loss</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(report.by_market).map(([mktId, metrics]) => (
                  <tr
                    key={mktId}
                    className="border-b border-border/10 hover:bg-white/[0.01]"
                  >
                    <td className="py-2.5 font-medium text-foreground/80">
                      {MARKET_NAMES[mktId] ?? `Mercado ${mktId}`}
                    </td>
                    <td className="py-2.5 text-right font-mono text-muted-foreground">
                      {metrics.n}
                    </td>
                    <td
                      className={`py-2.5 text-right font-mono ${
                        metrics.brier_score != null && metrics.brier_score < 0.25
                          ? "text-emerald-400"
                          : "text-foreground/70"
                      }`}
                    >
                      {metrics.brier_score != null ? metrics.brier_score.toFixed(4) : "\u2014"}
                    </td>
                    <td className="py-2.5 text-right font-mono text-foreground/70">
                      {metrics.log_loss != null ? metrics.log_loss.toFixed(4) : "\u2014"}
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
