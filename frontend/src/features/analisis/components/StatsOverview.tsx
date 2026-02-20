import React from "react";
import { BarChart3, ShieldCheck, Sigma } from "lucide-react";
import type { StatsResumenResponse } from "../viewModels";

interface StatsOverviewProps {
  stats: StatsResumenResponse | null;
  filteredTotal: number;
  loading?: boolean;
}

const StatCard: React.FC<{
  title: string;
  value: string;
  subtitle?: string;
  icon: React.ReactNode;
  accentClass?: string;
}> = ({ title, value, subtitle, icon, accentClass }) => {
  return (
    <div className="relative overflow-hidden rounded-2xl border border-border bg-muted p-5 shadow-lg shadow-black/20">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{title}</p>
          <div className={`mt-2 text-3xl font-bold ${accentClass ?? "text-foreground"}`}>{value}</div>
          {subtitle ? (
            <p className="mt-1 text-xs text-muted-foreground">{subtitle}</p>
          ) : null}
        </div>
        <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-black/10 text-muted-foreground">
          {icon}
        </div>
      </div>
      <div className="pointer-events-none absolute -right-6 -bottom-6 opacity-[0.06]">
        <div className="h-24 w-24 rounded-full bg-foreground" />
      </div>
    </div>
  );
};

export const StatsOverview: React.FC<StatsOverviewProps> = ({ stats, filteredTotal, loading }) => {
  const totalAnalisis = stats?.total_analisis ?? 0;
  const confianzaProm = stats?.confianza_promedio ?? 0;
  const kellyProm = stats?.kelly_promedio ?? 0;

  const topEquipo = stats?.top_equipos?.[0]?.equipo;
  const topEquipoN = stats?.top_equipos?.[0]?.analisis;

  return (
    <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
      <StatCard
        title="Total análisis"
        value={loading ? "…" : String(totalAnalisis)}
        subtitle={`Filtrados (página actual): ${filteredTotal}`}
        icon={<BarChart3 size={18} />}
        accentClass="text-foreground"
      />
      <StatCard
        title="Confianza promedio"
        value={loading ? "…" : `${(confianzaProm * 100).toFixed(1)}%`}
        subtitle={stats?.analisis_recientes ? `Calculado sobre últimos ${stats.analisis_recientes}` : ""}
        icon={<ShieldCheck size={18} />}
        accentClass="text-primary"
      />
      <StatCard
        title="Kelly promedio"
        value={loading ? "…" : `${(kellyProm * 100).toFixed(2)}%`}
        subtitle={topEquipo ? `Top equipo: ${topEquipo} (${topEquipoN})` : ""}
        icon={<Sigma size={18} />}
        accentClass="text-accent-amber"
      />
    </section>
  );
};
