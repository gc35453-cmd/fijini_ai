import React, { useCallback, useEffect, useState } from "react";
import { Loader2, AlertTriangle, Zap, Shield } from "lucide-react";
import {
  agentLog,
  agentPredict,
  isConsensusResult,
  type AgentLogEntry,
  type AgentPredictionResponse,
} from "../../../api/agents";

const AGENT_META: Record<string, { label: string; color: string }> = {
  form: { label: "Form", color: "bg-emerald-400" },
  tactical: { label: "Tactical", color: "bg-cyan-400" },
  market: { label: "Market", color: "bg-amber-400" },
  historical: { label: "Historical", color: "bg-violet-400" },
  context: { label: "Context", color: "bg-rose-400" },
};

function ProbBar({
  agentId,
  prediction,
  confidence,
  anomaly,
}: {
  agentId: string;
  prediction: number;
  confidence: number;
  anomaly: boolean;
}) {
  const meta = AGENT_META[agentId] ?? { label: agentId, color: "bg-muted-foreground" };
  const pct = (prediction * 100).toFixed(1);
  const conf = (confidence * 100).toFixed(0);

  return (
    <div className="group">
      <div className="mb-1.5 flex items-center justify-between text-[11px]">
        <div className="flex items-center gap-1.5">
          <div className={`h-2 w-2 rounded-full ${meta.color}`} />
          <span className="font-medium text-foreground/80">{meta.label}</span>
          {anomaly && (
            <AlertTriangle className="h-3 w-3 text-amber-400" />
          )}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-mono text-foreground/90">{pct}%</span>
          <span className="text-muted-foreground/40">conf {conf}%</span>
        </div>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.04]">
        <div
          className={`h-full rounded-full ${meta.color} transition-all duration-700`}
          style={{ width: `${prediction * 100}%`, opacity: 0.3 + confidence * 0.7 }}
        />
      </div>
    </div>
  );
}

interface AgentWarRoomProps {
  fixtureId: number;
  marketId: number;
  decimalOdds: number;
}

export const AgentWarRoom: React.FC<AgentWarRoomProps> = ({
  fixtureId,
  marketId,
  decimalOdds,
}) => {
  const [logEntries, setLogEntries] = useState<AgentLogEntry[]>([]);
  const [liveResult, setLiveResult] = useState<AgentPredictionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [liveLoading, setLiveLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Load historical log on mount
  useEffect(() => {
    setLoading(true);
    setError(null);
    setLiveResult(null);
    agentLog(fixtureId)
      .then((res) => {
        setLogEntries(res.entries.filter((e) => e.market_id === marketId));
      })
      .catch(() => {
        setLogEntries([]);
      })
      .finally(() => setLoading(false));
  }, [fixtureId, marketId]);

  const runLiveDebate = useCallback(async () => {
    setLiveLoading(true);
    setError(null);
    try {
      const result = await agentPredict(fixtureId, marketId, decimalOdds);
      setLiveResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al ejecutar el debate");
    } finally {
      setLiveLoading(false);
    }
  }, [fixtureId, marketId, decimalOdds]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-10">
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground/40" />
      </div>
    );
  }

  // Historical log view
  if (logEntries.length > 0 && !liveResult) {
    return (
      <div className="space-y-5">
        <div className="flex items-center justify-between">
          <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground/50">
            Registro historico
          </div>
          <button
            type="button"
            onClick={runLiveDebate}
            disabled={liveLoading}
            className="flex items-center gap-1.5 rounded-lg border border-primary/20 bg-primary/5 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-primary transition-colors hover:bg-primary/10 disabled:opacity-40"
          >
            {liveLoading ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Zap className="h-3 w-3" />
            )}
            Ejecutar debate en vivo
          </button>
        </div>

        <div className="space-y-3">
          {logEntries.map((entry) => (
            <ProbBar
              key={entry.id}
              agentId={entry.agent_id}
              prediction={entry.prediction}
              confidence={entry.confidence}
              anomaly={entry.anomaly_flag}
            />
          ))}
        </div>

        <div className="text-[10px] text-muted-foreground/30">
          Registrado: {new Date(logEntries[0].created_at).toLocaleString()}
        </div>
      </div>
    );
  }

  // Live result view
  if (liveResult) {
    if (isConsensusResult(liveResult)) {
      const cr = liveResult;
      return (
        <div className="space-y-5">
          {/* Consensus header */}
          <div className="flex items-center justify-between">
            <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground/50">
              Consenso en vivo
            </div>
            {cr.escalated && (
              <div className="flex items-center gap-1 rounded-md bg-amber-400/10 px-2 py-0.5 text-[10px] font-semibold text-amber-400">
                <Shield className="h-3 w-3" />
                Escalado
              </div>
            )}
          </div>

          {/* Main consensus metric */}
          <div className="glass-panel rounded-xl p-4 text-center">
            <div className="text-[10px] uppercase tracking-wider text-muted-foreground/50">
              Probabilidad consenso
            </div>
            <div className="mt-1 font-mono text-3xl font-bold text-primary">
              {(cr.consensus_probability * 100).toFixed(1)}%
            </div>
            <div className="mt-1 text-[10px] text-muted-foreground/50">
              Kelly: {(cr.kelly_fraction * 100).toFixed(2)}% &middot;{" "}
              {cr.is_bet_recommended ? (
                <span className="text-emerald-400">Apuesta recomendada</span>
              ) : (
                <span className="text-red-400">No apostar</span>
              )}
            </div>
          </div>

          {/* Impact matrix as bars */}
          <div className="space-y-3">
            {Object.entries(cr.impact_matrix).map(([agentId, impact]) => {
              const meta = AGENT_META[agentId] ?? {
                label: agentId,
                color: "bg-muted-foreground",
              };
              const isPositive = impact >= 0;

              return (
                <div key={agentId}>
                  <div className="mb-1 flex items-center justify-between text-[11px]">
                    <div className="flex items-center gap-1.5">
                      <div className={`h-2 w-2 rounded-full ${meta.color}`} />
                      <span className="font-medium text-foreground/80">{meta.label}</span>
                    </div>
                    <span
                      className={`font-mono ${isPositive ? "text-emerald-400" : "text-red-400"}`}
                    >
                      {isPositive ? "+" : ""}
                      {(impact * 100).toFixed(2)}%
                    </span>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Rationale */}
          <div className="rounded-xl border border-border/20 bg-white/[0.01] px-4 py-3">
            <div className="mb-1 text-[10px] uppercase tracking-wider text-muted-foreground/40">
              Rationale
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">{cr.rationale}</p>
          </div>

          {/* Context insight if escalated */}
          {cr.context_insight && (
            <div className="rounded-xl border border-amber-400/10 bg-amber-400/[0.02] px-4 py-3">
              <div className="mb-1 text-[10px] uppercase tracking-wider text-amber-400/60">
                Context Agent
              </div>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {cr.context_insight.rationale}
              </p>
              {cr.context_insight.sources.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {cr.context_insight.sources.map((src, i) => (
                    <span
                      key={i}
                      className="rounded bg-white/[0.03] px-1.5 py-0.5 text-[9px] text-muted-foreground/40"
                    >
                      {src}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      );
    }

    // NoBetSignal
    return (
      <div className="space-y-4 py-4 text-center">
        <div className="text-sm font-medium text-red-400">No Bet</div>
        <p className="text-xs text-muted-foreground">{liveResult.reason}</p>
        {Object.keys(liveResult.agent_predictions).length > 0 && (
          <div className="space-y-2 pt-2">
            {Object.entries(liveResult.agent_predictions).map(([agentId, pred]) => (
              <ProbBar
                key={agentId}
                agentId={agentId}
                prediction={pred}
                confidence={0.5}
                anomaly={false}
              />
            ))}
          </div>
        )}
      </div>
    );
  }

  // No data — prompt to run live
  return (
    <div className="flex flex-col items-center py-8 text-center">
      <Zap className="mb-3 h-6 w-6 text-muted-foreground/20" />
      <p className="text-xs text-muted-foreground/60">
        No hay datos de agentes para este fixture.
      </p>
      <button
        type="button"
        onClick={runLiveDebate}
        disabled={liveLoading}
        className="mt-4 flex items-center gap-1.5 rounded-lg border border-primary/20 bg-primary/5 px-4 py-2 text-xs font-semibold text-primary transition-colors hover:bg-primary/10 disabled:opacity-40"
      >
        {liveLoading ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
        ) : (
          <Zap className="h-3.5 w-3.5" />
        )}
        Ejecutar debate (~10s)
      </button>
      {error && <p className="mt-2 text-[10px] text-red-400">{error}</p>}
    </div>
  );
};
