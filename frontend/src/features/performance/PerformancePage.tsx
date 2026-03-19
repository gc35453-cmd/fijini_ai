import React, { useState } from "react";
import { BarChart3, Target, History } from "lucide-react";
import { OverviewTab } from "./components/OverviewTab";
import { CalibrationTab } from "./components/CalibrationTab";
import { BetHistoryTab } from "./components/BetHistoryTab";

type Tab = "overview" | "calibration" | "history";

const TABS: { id: Tab; label: string; icon: React.ReactNode }[] = [
  { id: "overview", label: "Resumen", icon: <BarChart3 className="h-3.5 w-3.5" /> },
  { id: "calibration", label: "Calibración", icon: <Target className="h-3.5 w-3.5" /> },
  { id: "history", label: "Historial", icon: <History className="h-3.5 w-3.5" /> },
];

export const PerformancePage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<Tab>("overview");

  return (
    <div className="page-enter space-y-5 px-6 py-6 lg:px-8">
      <section className="panel-strong rounded-[30px] p-6">
        <div className="eyebrow">
          Rendimiento
        </div>
        <h1 className="mt-2 text-3xl font-semibold tracking-[-0.04em] text-white">
          Evidencia visible, sin exceso de relato.
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-7 text-white/46">
          ROI, CLV, calibración e historial en una misma vista, con prioridad para la
          legibilidad y no para el efecto visual.
        </p>
      </section>

      <div className="panel-base inline-flex rounded-2xl p-1.5">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold uppercase tracking-wider transition-colors ${
              activeTab === tab.id
                ? "bg-primary/10 text-primary"
                : "text-muted-foreground/55 hover:bg-white/[0.03] hover:text-muted-foreground"
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === "overview" && <OverviewTab />}
      {activeTab === "calibration" && <CalibrationTab />}
      {activeTab === "history" && <BetHistoryTab />}
    </div>
  );
};
