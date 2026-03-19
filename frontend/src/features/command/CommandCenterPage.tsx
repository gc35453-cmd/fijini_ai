import React, { useEffect } from "react";
import { Link } from "react-router-dom";
import { Crosshair, TrendingUp, BarChart3 } from "lucide-react";
import { usePerformanceStore } from "../../stores/usePerformanceStore";
import { PipelinePulse } from "./components/PipelinePulse";
import { MetricCards } from "./components/MetricCards";
import { PipelineTimeline } from "./components/PipelineTimeline";
import { TodaysPicksPreview } from "./components/TodaysPicksPreview";

// ---------------------------------------------------------------------------
// Quick Links (kept from Phase 1)
// ---------------------------------------------------------------------------

function QuickLinks() {
  const links = [
    {
      to: "/app/picks",
      icon: <Crosshair size={20} />,
      iconBg: "bg-primary/10 text-primary",
      title: "Picks",
      desc: "Selección prioritaria, valor estimado y detalle por fixture",
    },
    {
      to: "/app/rendimiento",
      icon: <TrendingUp size={20} />,
      iconBg: "bg-cyan-400/10 text-cyan-400",
      title: "Rendimiento",
      desc: "ROI, CLV, calibración e historial verificable",
    },
    {
      to: "/app/cuenta",
      icon: <BarChart3 size={20} />,
      iconBg: "bg-violet-400/10 text-violet-400",
      title: "Cuenta",
      desc: "Preferencias, perfil y lectura personal del producto",
    },
  ];

  return (
    <section className="space-y-3">
      <div>
        <div className="eyebrow">Explorar</div>
        <h2 className="mt-2 text-xl font-semibold tracking-[-0.03em] text-foreground">
          Módulos listos para hoy.
        </h2>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {links.map((l) => (
          <Link
            key={l.to}
            to={l.to}
            className="panel-base flex items-center gap-4 rounded-[24px] p-5 transition hover:border-primary/20 hover:bg-primary/[0.04]"
          >
            <div className={`flex h-10 w-10 items-center justify-center rounded-xl ${l.iconBg}`}>
              {l.icon}
            </div>
            <div>
              <div className="text-sm font-semibold">{l.title}</div>
              <div className="text-xs leading-6 text-muted-foreground">{l.desc}</div>
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export const CommandCenterPage: React.FC = () => {
  const { metrics, fetchMetrics } = usePerformanceStore();

  useEffect(() => {
    fetchMetrics();
  }, [fetchMetrics]);

  const overall = metrics?.overall;
  const hasBets = (overall?.total_bets ?? 0) > 0;
  const hasSettled = (overall?.settled_bets ?? 0) > 0;

  return (
    <div className="page-enter space-y-5 px-4 py-4 lg:px-6 lg:py-5">
      <section className="panel-strong rounded-[30px] p-6 lg:p-7">
        <div className="grid gap-5 xl:grid-cols-[1.2fr_0.8fr]">
          <div>
            <div className="eyebrow">Centro de control</div>
            <h1 className="mt-2 text-3xl font-semibold tracking-[-0.04em] text-white">
              Lectura diaria del sistema y del mercado.
            </h1>
            <p className="mt-3 max-w-2xl text-sm leading-7 text-white/46">
              La home del producto concentra el estado operativo, la selección del día
              y la evidencia de rendimiento sin convertir la interfaz en un backoffice.
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-1">
            <div className="panel-base rounded-[22px] p-4">
              <div className="eyebrow">Estado</div>
              <p className="mt-2 text-sm font-medium text-white/84">
                Pipeline, alertas y actividad en una lectura breve.
              </p>
            </div>
            <div className="panel-base rounded-[22px] p-4">
              <div className="eyebrow">Selección</div>
              <p className="mt-2 text-sm font-medium text-white/84">
                Picks del día ordenados para decidir rápido.
              </p>
            </div>
            <div className="panel-base rounded-[22px] p-4">
              <div className="eyebrow">Evidencia</div>
              <p className="mt-2 text-sm font-medium text-white/84">
                ROI, CLV y calibración visibles desde el primer vistazo.
              </p>
            </div>
          </div>
        </div>
      </section>

      <PipelinePulse />
      <MetricCards overall={overall} hasBets={hasBets} hasSettled={hasSettled} />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[1fr_1fr]">
        <TodaysPicksPreview />
        <PipelineTimeline />
      </div>
      <QuickLinks />
    </div>
  );
};
