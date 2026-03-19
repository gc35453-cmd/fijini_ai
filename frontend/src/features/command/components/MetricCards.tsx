import React from "react";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";
import type { PerformanceOverall } from "../../../api/papertrade";

interface MetricCardProps {
  label: string;
  value: string;
  subtitle?: string;
  trend?: "up" | "down" | "neutral";
  accentClass: string;
}

function MetricCard({ label, value, subtitle, trend, accentClass }: MetricCardProps) {
  const TrendIcon =
    trend === "up" ? TrendingUp : trend === "down" ? TrendingDown : Minus;

  return (
    <div className="panel-base rounded-[22px] p-4 transition-colors hover:border-primary/18">
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          {label}
        </span>
        {trend && (
          <TrendIcon
            className={`h-3.5 w-3.5 ${
              trend === "up"
                ? "text-emerald-400"
                : trend === "down"
                  ? "text-red-400"
                  : "text-muted-foreground/50"
            }`}
          />
        )}
      </div>
      <div className={`mt-2.5 font-mono text-[28px] font-bold leading-none tracking-tighter ${accentClass}`}>
        {value}
      </div>
      {subtitle && (
        <div className="mt-2 text-[11px] leading-5 text-muted-foreground">{subtitle}</div>
      )}
    </div>
  );
}

function resolvedCountLabel(hasSettled: boolean, settledBets: number | undefined) {
  if (!hasSettled) return "Sin apuestas liquidadas";
  return `${settledBets ?? 0} liquidadas`;
}

function winSummary(wins: number | undefined, settledBets: number | undefined) {
  if (!settledBets) return undefined;
  const losses = Math.max(0, settledBets - (wins ?? 0));
  return `${wins ?? 0} ganadas / ${losses} perdidas`;
}

interface MetricCardsProps {
  overall: PerformanceOverall | undefined;
  hasBets: boolean;
  hasSettled: boolean;
}

export const MetricCards: React.FC<MetricCardsProps> = ({ overall, hasBets, hasSettled }) => {
  if (!hasBets) {
    return (
      <div className="panel-base rounded-[24px] p-8 text-center">
        <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-muted-foreground/5">
          <Minus className="h-5 w-5 text-muted-foreground/40" />
        </div>
        <p className="text-sm font-medium text-muted-foreground">
          Señales en preparación
        </p>
        <p className="mx-auto mt-1.5 max-w-sm text-xs leading-relaxed text-muted-foreground/50">
          Las métricas aparecen cuando el sistema ya generó picks y existen apuestas
          resueltas para medir su lectura.
        </p>
      </div>
    );
  }

  const roi = overall?.roi_sum ?? 0;
  const clv = overall?.avg_clv ?? 0;
  const beatClose = overall?.beat_close_rate ?? 0;
  const winrate = overall?.winrate ?? 0;

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <MetricCard
        label="ROI neto"
        value={`${roi >= 0 ? "+" : ""}${roi.toFixed(2)}u`}
        subtitle={resolvedCountLabel(hasSettled, overall?.settled_bets)}
        trend={roi > 0 ? "up" : roi < 0 ? "down" : "neutral"}
        accentClass={roi >= 0 ? "text-emerald-400" : "text-red-400"}
      />
      <MetricCard
        label="CLV medio"
        value={clv !== 0 ? `${(clv * 100).toFixed(2)}%` : "\u2014"}
        subtitle="Lectura frente al cierre del mercado"
        trend={clv > 0 ? "up" : clv < 0 ? "down" : "neutral"}
        accentClass={clv > 0 ? "text-emerald-400" : clv < 0 ? "text-red-400" : "text-amber-400"}
      />
      <MetricCard
        label="Cierre ganado"
        value={beatClose > 0 ? `${(beatClose * 100).toFixed(1)}%` : "\u2014"}
        subtitle="Apuestas que mejoraron el cierre"
        trend={beatClose > 0.5 ? "up" : "neutral"}
        accentClass="text-cyan-400"
      />
      <MetricCard
        label="Acierto"
        value={winrate > 0 ? `${(winrate * 100).toFixed(1)}%` : "\u2014"}
        subtitle={overall ? winSummary(overall.wins, overall.settled_bets) : undefined}
        trend={winrate > 0.5 ? "up" : winrate > 0 ? "down" : "neutral"}
        accentClass="text-amber-400"
      />
    </div>
  );
};
