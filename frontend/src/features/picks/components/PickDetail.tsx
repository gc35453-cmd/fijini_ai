import React, { useEffect, useState } from "react";
import { X, Loader2, BarChart3, Zap } from "lucide-react";
import type { PapertradeBetRow, ValueReportItem, ValueReportResponse } from "../../../api/papertrade";
import { papertradeValueReport } from "../../../api/papertrade";
import { AgentWarRoom } from "./AgentWarRoom";

// ---------------------------------------------------------------------------
// Value Report tab
// ---------------------------------------------------------------------------

function ValueReportTab({ bet }: { bet: PapertradeBetRow }) {
  const [report, setReport] = useState<ValueReportResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    setReport(null);
    papertradeValueReport(bet.fixture_id)
      .then(setReport)
      .catch((err) => setError(err instanceof Error ? err.message : "Error"))
      .finally(() => setLoading(false));
  }, [bet.fixture_id]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-10">
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground/40" />
      </div>
    );
  }

  if (error || !report) {
    return (
      <div className="py-6 text-center text-xs text-muted-foreground/50">
        {error ?? "Sin lectura de valor disponible para este fixture."}
      </div>
    );
  }

  const byMarket = report.items.reduce<Record<number, ValueReportItem[]>>((acc, item) => {
    (acc[item.market_id] ??= []).push(item);
    return acc;
  }, {});

  const impliedProb = 1 / bet.odd_exec;
  const modelProb = bet.fair_odds ? 1 / bet.fair_odds : null;
  const edge = bet.edge ?? 0;
  const positiveEdge = Math.max(edge, 0);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3">
        <div className="panel-base rounded-xl p-3.5">
          <div className="text-[10px] uppercase tracking-wider text-muted-foreground/40">
            Cuota de mercado
          </div>
          <div className="mt-1.5 font-mono text-xl font-bold text-foreground/90">
            {bet.odd_exec.toFixed(2)}
          </div>
          <div className="mt-0.5 text-[10px] text-muted-foreground/40">
            Implica {(impliedProb * 100).toFixed(1)}%
          </div>
        </div>
        <div className="rounded-xl border border-primary/15 bg-primary/[0.05] p-3.5">
          <div className="text-[10px] uppercase tracking-wider text-primary/50">
            Modelo Avenor
          </div>
          <div className="mt-1.5 font-mono text-xl font-bold text-primary">
            {modelProb != null ? `${(modelProb * 100).toFixed(1)}%` : "\u2014"}
          </div>
          <div className="mt-0.5 text-[10px] text-primary/40">Probabilidad calibrada</div>
        </div>
      </div>

      <div>
        <div className="mb-1.5 flex items-center justify-between text-[11px]">
          <span className="text-muted-foreground/60">Ventaja</span>
          <span className={`font-mono font-semibold ${edge >= 0 ? "text-emerald-400" : "text-red-400"}`}>
            {edge > 0 ? "+" : ""}
            {(edge * 100).toFixed(2)}%
          </span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.04]">
          <div
            className="h-full rounded-full bg-white/10"
            style={{ width: `${impliedProb * 100}%` }}
          />
          <div
            className="relative -mt-1.5 h-1.5 rounded-full bg-gradient-to-r from-emerald-400/60 to-emerald-400/30"
            style={{
              width: `${Math.min(positiveEdge * 100, 100 - impliedProb * 100)}%`,
              marginLeft: `${impliedProb * 100}%`,
            }}
          />
        </div>
      </div>

      <div className="flex gap-3">
        <div className="panel-base flex-1 rounded-lg px-3 py-2.5">
          <div className="text-[9px] uppercase tracking-wider text-muted-foreground/40">
            Stake sugerido
          </div>
          <div className="mt-1 font-mono text-sm font-semibold text-foreground/80">
            {bet.stake != null ? `${(bet.stake * 100).toFixed(2)}%` : "\u2014"}
          </div>
        </div>
        <div className="panel-base flex-1 rounded-lg px-3 py-2.5">
          <div className="text-[9px] uppercase tracking-wider text-muted-foreground/40">EV por unidad</div>
          <div className="mt-1 font-mono text-sm font-semibold text-foreground/80">
            {bet.ev_market != null ? (
              <span className={bet.ev_market > 0 ? "text-emerald-400" : "text-red-400"}>
                {bet.ev_market > 0 ? "+" : ""}
                {bet.ev_market.toFixed(3)}
              </span>
            ) : (
              "\u2014"
            )}
          </div>
        </div>
        {bet.clv != null && (
          <div className="panel-base flex-1 rounded-lg px-3 py-2.5">
            <div className="text-[9px] uppercase tracking-wider text-muted-foreground/40">CLV</div>
            <div className="mt-1 font-mono text-sm font-semibold">
              <span className={bet.clv > 0 ? "text-emerald-400" : "text-red-400"}>
                {bet.clv > 0 ? "+" : ""}
                {(bet.clv * 100).toFixed(1)}%
              </span>
            </div>
          </div>
        )}
      </div>

      {Object.entries(byMarket).map(([mktId, items]) => (
        <div key={mktId}>
          <div className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/40">
            Mercado {mktId} &middot; {items.length} opciones
          </div>
          <div className="space-y-1.5">
            {items.map((item) => {
              const isSelected = item.selection_key === bet.selection;
              return (
                <div
                  key={item.odds_snapshot_id}
                  className={`flex items-center justify-between rounded-lg px-3 py-2 text-[11px] ${
                    isSelected
                      ? "border border-primary/15 bg-primary/[0.05]"
                      : "panel-base border-transparent"
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <span className={`font-medium ${isSelected ? "text-primary" : "text-foreground/70"}`}>
                      {item.provider_selection}
                    </span>
                    {item.decision && (
                      <span className="rounded bg-emerald-400/10 px-1 py-0.5 text-[9px] font-bold text-emerald-400">
                        ACTIVA
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-4 font-mono">
                    <span className="text-muted-foreground/50">{item.odds.toFixed(2)}</span>
                    {item.model_prob != null && (
                      <span className="text-foreground/70">
                        {(item.model_prob * 100).toFixed(1)}%
                      </span>
                    )}
                    {item.ev != null && (
                      <span className={item.ev > 0 ? "text-emerald-400" : "text-red-400/60"}>
                        {item.ev > 0 ? "+" : ""}
                        {item.ev.toFixed(3)}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ))}

      {report.warnings.length > 0 && (
        <div className="space-y-1">
          {report.warnings.map((w, i) => (
            <div
              key={i}
              className="rounded-lg border border-amber-400/10 bg-amber-400/[0.02] px-3 py-2 text-[10px] text-amber-400/70"
            >
              [M{w.market_id}] {w.reason}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main Side Panel
// ---------------------------------------------------------------------------

type Tab = "value" | "agents";

interface PickDetailProps {
  bet: PapertradeBetRow;
  onClose: () => void;
}

export const PickDetail: React.FC<PickDetailProps> = ({ bet, onClose }) => {
  const [activeTab, setActiveTab] = useState<Tab>("value");

  useEffect(() => {
    setActiveTab("value");
  }, [bet.id]);

  const fixture =
    bet.home_team && bet.away_team
      ? `${bet.home_team} vs ${bet.away_team}`
      : `Fixture #${bet.fixture_id}`;

  const tabs: { id: Tab; label: string; icon: React.ReactNode }[] = [
    { id: "value", label: "Lectura", icon: <BarChart3 className="h-3 w-3" /> },
    { id: "agents", label: "Agentes", icon: <Zap className="h-3 w-3" /> },
  ];

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start justify-between border-b border-border/20 px-5 pb-4 pt-5">
        <div className="min-w-0 pr-4">
          <h3 className="truncate text-sm font-bold text-foreground/90">{fixture}</h3>
          <div className="mt-1 flex items-center gap-2 text-[11px] text-muted-foreground/60">
            <span>{bet.market_name}</span>
            <span className="font-medium text-primary">{bet.selection}</span>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-border/20 text-muted-foreground/40 transition-colors hover:text-foreground"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="flex border-b border-border/15 px-5">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
              activeTab === tab.id
                ? "border-primary text-primary"
                : "border-transparent text-muted-foreground/40 hover:text-muted-foreground"
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto px-5 py-4">
        {activeTab === "value" && <ValueReportTab bet={bet} />}
        {activeTab === "agents" && (
          <AgentWarRoom
            fixtureId={bet.fixture_id}
            marketId={bet.market_id}
            decimalOdds={bet.odd_exec}
          />
        )}
      </div>
    </div>
  );
};
