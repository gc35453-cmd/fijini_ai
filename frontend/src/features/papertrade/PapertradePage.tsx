import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  papertradeListBets,
  papertradePick,
  papertradeSettle,
  papertradeSummary,
} from "../../api/papertrade";
import type {
  PapertradeBetRow,
  PapertradeListResponse,
  PapertradePickParams,
  PapertradePickResponse,
  PapertradeSummaryResponse,
} from "../../api/papertrade";
import {
  pipelineCreateRun,
  pipelineGetObservability,
  pipelineGetRun,
  pipelineGetSchedulerStatus,
  pipelineListRuns,
} from "../../api/pipeline";
import type {
  PipelineObservabilityResponse,
  PipelineRun,
  PipelineSchedulerStatus,
} from "../../api/pipeline";
import apiClient from "../../lib/apiClient";
import { humanizeSignalNote } from "../../lib/signalNote";
import {
  buildPipelineEnqueueMessage,
  findActivePipelineRun,
  pipelineStatusClass,
  pipelineStatusLabel,
  resolvePipelineCompletionFeedback,
  shouldDisablePipelineActions,
} from "./pipelineControlLogic";

interface CalibrationBucket {
  bucket: string;
  n: number;
  mean_predicted: number;
  observed_rate: number;
  calibration_error: number;
}

interface CalibrationReport {
  n_samples: number;
  brier_score: number | null;
  log_loss: number | null;
  ece: number | null;
  buckets: CalibrationBucket[];
  by_market: Record<string, { n: number; brier_score: number; log_loss: number }>;
}

type PickFormState = {
  snapshot_date: string;
  market_id: string;
  min_edge: number;
  min_ev: number;
  min_odds: number;
  max_odds: number;
  max_bets_per_fixture: number;
  only_complete_baseline: boolean;
  include_incomplete: boolean;
  limit: number;
};

type RiskProfile = "conservative" | "balanced" | "aggressive";

const RISK_PRESETS: Record<
  RiskProfile,
  {
    label: string;
    description: string;
    values: Partial<PickFormState>;
  }
> = {
  conservative: {
    label: "Conservador",
    description: "Menos picks y reglas mas exigentes.",
    values: {
      min_edge: 0.05,
      min_ev: 0.03,
      min_odds: 1.2,
      max_odds: 4.0,
      max_bets_per_fixture: 1,
      only_complete_baseline: true,
      include_incomplete: false,
      limit: 2,
    },
  },
  balanced: {
    label: "Balanceado",
    description: "Equilibrio entre cantidad y calidad de picks.",
    values: {
      min_edge: 0.03,
      min_ev: 0.02,
      min_odds: 1.1,
      max_odds: 8.0,
      max_bets_per_fixture: 1,
      only_complete_baseline: true,
      include_incomplete: false,
      limit: 3,
    },
  },
  aggressive: {
    label: "Exploratorio",
    description: "Mayor cobertura, incluye picks mas riesgosos.",
    values: {
      min_edge: 0.0,
      min_ev: 0.0,
      min_odds: 1.1,
      max_odds: 10.0,
      max_bets_per_fixture: 1,
      only_complete_baseline: false,
      include_incomplete: true,
      limit: 8,
    },
  },
};

const DEFAULT_PICK_FORM: PickFormState = {
  snapshot_date: "",
  market_id: "",
  min_edge: 0.03,
  min_ev: 0.02,
  min_odds: 1.1,
  max_odds: 8.0,
  max_bets_per_fixture: 1,
  only_complete_baseline: true,
  include_incomplete: false,
  limit: 3,
};

const formatNum = (value: number | null | undefined, digits = 2): string => {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
};

const formatPct = (value: number | null | undefined): string => {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
};

const formatDate = (value: string | null | undefined): string => {
  if (!value) return "—";
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleString();
};

const resultLabel = (value: number | null): string => {
  if (value === 1) return "GANADA";
  if (value === 0) return "PERDIDA";
  return "PENDIENTE";
};

const resultClass = (value: number | null): string => {
  if (value === 1) return "text-primary";
  if (value === 0) return "text-destructive";
  return "text-muted-foreground";
};

export const PapertradePage: React.FC = () => {
  const [pickForm, setPickForm] = useState<PickFormState>(DEFAULT_PICK_FORM);
  const [riskProfile, setRiskProfile] = useState<RiskProfile>("balanced");
  const [showAdvanced, setShowAdvanced] = useState<boolean>(false);
  const [showTechnical, setShowTechnical] = useState<boolean>(false);

  const [summary, setSummary] = useState<PapertradeSummaryResponse | null>(null);
  const [bets, setBets] = useState<PapertradeListResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [pickRunning, setPickRunning] = useState<boolean>(false);
  const [settleRunning, setSettleRunning] = useState<boolean>(false);
  const [pickResult, setPickResult] = useState<PapertradePickResponse | null>(null);
  const [settleCount, setSettleCount] = useState<number | null>(null);
  const [clvUpdated, setClvUpdated] = useState<number | null>(null);
  const [calibration, setCalibration] = useState<CalibrationReport | null>(null);
  const [pipelineRuns, setPipelineRuns] = useState<PipelineRun[]>([]);
  const [pipelineObservability, setPipelineObservability] = useState<PipelineObservabilityResponse | null>(null);
  const [pipelineScheduler, setPipelineScheduler] = useState<PipelineSchedulerStatus | null>(null);
  const [pipelineActionRunning, setPipelineActionRunning] = useState<boolean>(false);
  const [pipelineMessage, setPipelineMessage] = useState<string | null>(null);
  const [pipelineError, setPipelineError] = useState<string | null>(null);

  const applyRiskProfile = (profile: RiskProfile) => {
    setRiskProfile(profile);
    setPickForm((prev) => ({
      ...prev,
      ...RISK_PRESETS[profile].values,
    }));
  };

  const loadPipelineControl = useCallback(async () => {
    try {
      const [runsRes, observabilityRes, schedulerRes] = await Promise.all([
        pipelineListRuns({ limit: 10, offset: 0 }),
        pipelineGetObservability(180),
        pipelineGetSchedulerStatus(),
      ]);
      setPipelineRuns(Array.isArray(runsRes.items) ? runsRes.items : []);
      setPipelineObservability(observabilityRes);
      setPipelineScheduler(schedulerRes);
      setPipelineError(null);
    } catch (err) {
      console.error("Error loading pipeline control", err);
      setPipelineRuns([]);
      setPipelineObservability(null);
      setPipelineScheduler(null);
      setPipelineError("No se pudo cargar el panel de corrida diaria.");
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, betsRes, calibRes] = await Promise.all([
        papertradeSummary(),
        papertradeListBets({ limit: 200, offset: 0 }),
        apiClient
          .get<CalibrationReport>("/papertrade/calibration-report")
          .then((r) => r.data)
          .catch(() => null),
      ]);
      setSummary(summaryRes);
      setBets(betsRes);
      setCalibration(calibRes);
      await loadPipelineControl();
    } catch (err) {
      console.error("Error loading papertrade data", err);
      setError("No se pudo cargar la simulacion de apuestas.");
      setSummary(null);
      setBets(null);
    } finally {
      setLoading(false);
    }
  }, [loadPipelineControl]);

  useEffect(() => {
    void load();
  }, [load]);

  const handlePick = async () => {
    setPickRunning(true);
    setError(null);
    try {
      const payload: PapertradePickParams = {
        snapshot_date: pickForm.snapshot_date || undefined,
        market_id: pickForm.market_id ? Number(pickForm.market_id) : null,
        min_edge: Number.isFinite(pickForm.min_edge) ? pickForm.min_edge : 0,
        min_ev: Number.isFinite(pickForm.min_ev) ? pickForm.min_ev : 0,
        min_odds: Number.isFinite(pickForm.min_odds) ? pickForm.min_odds : undefined,
        max_odds: Number.isFinite(pickForm.max_odds) ? pickForm.max_odds : undefined,
        max_bets_per_fixture: Number.isFinite(pickForm.max_bets_per_fixture)
          ? pickForm.max_bets_per_fixture
          : undefined,
        only_complete_baseline: pickForm.only_complete_baseline,
        include_incomplete: pickForm.include_incomplete,
        limit: Math.max(1, Math.min(1000, Math.trunc(pickForm.limit))),
      };

      const res = await papertradePick(payload);
      setPickResult(res);
      await load();
    } catch (err) {
      console.error("Error running papertrade pick", err);
      setError("No se pudo generar la simulacion. Ajusta el perfil o filtros.");
    } finally {
      setPickRunning(false);
    }
  };

  const handleSettle = async () => {
    setSettleRunning(true);
    setError(null);
    try {
      const res = await papertradeSettle();
      setSettleCount(res.settled_count);
      setClvUpdated(res.clv_updated);
      await load();
    } catch (err) {
      console.error("Error running papertrade settle", err);
      setError("No se pudo actualizar resultados.");
    } finally {
      setSettleRunning(false);
    }
  };

  const handleStartPipelineRun = async (dryRun: boolean) => {
    setPipelineActionRunning(true);
    setPipelineMessage(null);
    setPipelineError(null);
    try {
      const run = await pipelineCreateRun({
        operating_day_utc: new Date().toISOString().slice(0, 10),
        dry_run: dryRun,
        force: false,
      });
      setPipelineMessage(buildPipelineEnqueueMessage(run));
      await loadPipelineControl();
    } catch (err) {
      console.error("Error starting pipeline run", err);
      setPipelineError("No se pudo iniciar la corrida diaria.");
    } finally {
      setPipelineActionRunning(false);
    }
  };

  useEffect(() => {
    const active = findActivePipelineRun(pipelineRuns);
    if (!active) return;

    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const latest = await pipelineGetRun(active.id);
          setPipelineRuns((prev) => {
            const hasRun = prev.some((row) => row.id === latest.id);
            if (!hasRun) return [latest, ...prev];
            return prev.map((row) => (row.id === latest.id ? latest : row));
          });
          const feedback = resolvePipelineCompletionFeedback(latest);
          if (feedback.message) {
            setPipelineMessage(feedback.message);
            setPipelineError(null);
          }
          if (feedback.error) {
            setPipelineError(feedback.error);
            setPipelineMessage(null);
          }
          if (feedback.shouldReload) {
            await loadPipelineControl();
          }
        } catch (err) {
          console.error("Error polling pipeline run", err);
        }
      })();
    }, 4000);

    return () => window.clearInterval(timer);
  }, [pipelineRuns, loadPipelineControl]);

  const betItems: PapertradeBetRow[] = bets?.items ?? [];
  const activePipelineRun = useMemo(() => findActivePipelineRun(pipelineRuns), [pipelineRuns]);
  const pipelineRunInProgress = activePipelineRun != null;
  const pipelineActionsDisabled = shouldDisablePipelineActions({
    pipelineActionRunning,
    pipelineRunInProgress,
  });

  const settledCount = (summary?.wins ?? 0) + (summary?.losses ?? 0);
  const quickHint = useMemo(() => {
    if (!summary) return "";
    if (summary.total_bets === 0) {
      return "Todavia no hay simulaciones. Empeza con el paso 1.";
    }
    if (summary.pending > 0) {
      return "Tenes simulaciones pendientes. Usa 'Actualizar resultados' para cerrarlas cuando haya marcador final.";
    }
    return "Todas las simulaciones actuales estan liquidadas.";
  }, [summary]);

  return (
    <div className="px-6 py-6 space-y-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-bold text-foreground">Simulacion de apuestas</h1>
        <p className="text-sm text-muted-foreground">
          Flujo recomendado: 1) generar simulaciones, 2) actualizar resultados, 3) revisar tasa de exito.
        </p>
      </header>

      <section className="bg-muted border border-border rounded-2xl p-4">
        <h2 className="text-foreground font-semibold mb-3">Flujo rapido</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-sm">
          <div className="bg-secondary rounded-lg p-3 border border-border">
            <p className="text-xs text-muted-foreground mb-1">Paso 1</p>
            <p className="text-foreground font-medium">Elegi perfil y genera picks</p>
          </div>
          <div className="bg-secondary rounded-lg p-3 border border-border">
            <p className="text-xs text-muted-foreground mb-1">Paso 2</p>
            <p className="text-foreground font-medium">Actualiza resultados cuando cierren partidos</p>
          </div>
          <div className="bg-secondary rounded-lg p-3 border border-border">
            <p className="text-xs text-muted-foreground mb-1">Paso 3</p>
            <p className="text-foreground font-medium">Mira tasa de exito y retorno en Scoreboard</p>
          </div>
        </div>
      </section>

      <section className="bg-muted border border-border rounded-2xl p-4 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4">
          <div>
            <h2 className="text-foreground font-semibold">Control de corrida diaria</h2>
            <p className="text-xs text-muted-foreground mt-1">
              Orquesta ingestión, sync de odds, señales, picks y settle desde UI.
            </p>
            <p className="text-xs text-muted-foreground mt-1">
              Scheduler:{" "}
              {pipelineScheduler?.enabled
                ? `habilitado${pipelineScheduler.next_run_utc ? ` (próxima: ${formatDate(pipelineScheduler.next_run_utc)})` : ""}`
                : "deshabilitado"}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="px-4 py-2 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 text-sm disabled:opacity-60"
              onClick={() => void handleStartPipelineRun(false)}
              disabled={pipelineActionsDisabled}
            >
              {pipelineActionRunning ? "Encolando..." : "Ejecutar corrida diaria"}
            </button>
            <button
              type="button"
              className="px-4 py-2 rounded-lg border border-border bg-background text-foreground hover:bg-secondary text-sm disabled:opacity-60"
              onClick={() => void handleStartPipelineRun(true)}
              disabled={pipelineActionsDisabled}
            >
              Dry-run
            </button>
            <button
              type="button"
              className="px-4 py-2 rounded-lg border border-border bg-background text-foreground hover:bg-secondary text-sm"
              onClick={() => void loadPipelineControl()}
              disabled={pipelineActionRunning}
            >
              Refrescar estado
            </button>
          </div>
        </div>

        {activePipelineRun && (
          <div className="bg-secondary border border-border rounded-xl p-3 text-sm">
            Corrida activa #{activePipelineRun.id} ({activePipelineRun.status}) para{" "}
            <span className="font-medium">{activePipelineRun.operating_day_utc}</span>.
          </div>
        )}

        {pipelineMessage && (
          <div className="bg-ring/10 border border-ring/30 rounded-xl p-3 text-sm text-foreground">
            {pipelineMessage}
          </div>
        )}

        {pipelineError && (
          <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
            {pipelineError}
          </div>
        )}

        {pipelineObservability && (
          <div className="bg-secondary border border-border rounded-xl p-3 space-y-3">
            <div className="flex flex-wrap gap-2">
              {(pipelineObservability.alerts.length === 0 ? ["sin_alertas"] : pipelineObservability.alerts).map((alert) => (
                <span
                  key={alert}
                  className={
                    "px-2 py-1 rounded-full text-xs border " +
                    (alert === "sin_alertas"
                      ? "bg-primary/10 border-primary/30 text-primary"
                      : "bg-destructive/10 border-destructive/30 text-destructive")
                  }
                >
                  {alert}
                </span>
              ))}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs text-muted-foreground">
              <div>
                <div>stale_fixtures_results</div>
                <div className="text-foreground font-medium">
                  {pipelineObservability.stale_fixtures_results.is_stale ? "sí" : "no"}
                </div>
              </div>
              <div>
                <div>no_matches_for_operating_day</div>
                <div className="text-foreground font-medium">
                  {pipelineObservability.no_matches_for_operating_day ? "sí" : "no"}
                </div>
              </div>
              <div>
                <div>failed_last_run</div>
                <div className="text-foreground font-medium">
                  {pipelineObservability.failed_last_run ? "sí" : "no"}
                </div>
              </div>
            </div>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full min-w-[840px] text-sm">
            <thead>
              <tr className="text-left text-muted-foreground border-b border-border">
                <th className="py-2 pr-3">Run</th>
                <th className="py-2 pr-3">Día operativo UTC</th>
                <th className="py-2 pr-3">Estado</th>
                <th className="py-2 pr-3">Trigger</th>
                <th className="py-2 pr-3">Inicio</th>
                <th className="py-2 pr-3">Fin</th>
                <th className="py-2 pr-3">Error</th>
              </tr>
            </thead>
            <tbody>
              {pipelineRuns.map((run) => (
                <tr key={run.id} className="border-b border-border align-top">
                  <td className="py-2 pr-3 text-foreground font-medium">#{run.id}</td>
                  <td className="py-2 pr-3 text-foreground">{run.operating_day_utc}</td>
                  <td className={`py-2 pr-3 font-semibold ${pipelineStatusClass(run.status)}`}>
                    {pipelineStatusLabel(run.status)}
                  </td>
                  <td className="py-2 pr-3 text-muted-foreground">{run.trigger_source}</td>
                  <td className="py-2 pr-3 text-muted-foreground">{formatDate(run.started_at_utc)}</td>
                  <td className="py-2 pr-3 text-muted-foreground">{formatDate(run.finished_at_utc)}</td>
                  <td className="py-2 pr-3 text-destructive text-xs">{run.error_message ?? "—"}</td>
                </tr>
              ))}
              {pipelineRuns.length === 0 && (
                <tr>
                  <td colSpan={7} className="py-4 text-center text-muted-foreground">
                    Sin corridas registradas todavía.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="bg-muted border border-border rounded-2xl p-4 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4">
          <div>
            <h2 className="text-foreground font-semibold">Configuracion simple</h2>
            <p className="text-xs text-muted-foreground mt-1">{RISK_PRESETS[riskProfile].description}</p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              className="px-4 py-2 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 text-sm disabled:opacity-60"
              onClick={handlePick}
              disabled={pickRunning || settleRunning}
            >
              {pickRunning ? "Generando..." : "1) Generar simulacion"}
            </button>
            <button
              type="button"
              className="px-4 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm disabled:opacity-60"
              onClick={handleSettle}
              disabled={pickRunning || settleRunning}
            >
              {settleRunning ? "Actualizando..." : "2) Actualizar resultados"}
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Perfil de riesgo</span>
            <select
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={riskProfile}
              onChange={(e) => {
                applyRiskProfile(e.target.value as RiskProfile);
              }}
            >
              <option value="conservative">Conservador</option>
              <option value="balanced">Balanceado</option>
              <option value="aggressive">Exploratorio</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Mercado</span>
            <select
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.market_id}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, market_id: e.target.value }));
              }}
            >
              <option value="">Todos</option>
              <option value="1">1 - Match Winner</option>
              <option value="5">5 - Goals Over/Under</option>
              <option value="8">8 - Both Teams Score</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Cantidad de simulaciones</span>
            <input
              type="number"
              min={1}
              max={20}
              step={1}
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.limit}
              onChange={(e) => {
                const next = Math.max(1, Math.min(20, Number(e.target.value) || 1));
                setPickForm((prev) => ({ ...prev, limit: next }));
              }}
            />
          </label>
        </div>

        <div className="flex items-center justify-between">
          <p className="text-xs text-muted-foreground">{quickHint}</p>
          <button
            type="button"
            className="text-sm text-primary hover:text-primary/80"
            onClick={() => setShowAdvanced((prev) => !prev)}
          >
            {showAdvanced ? "Ocultar ajustes avanzados" : "Mostrar ajustes avanzados"}
          </button>
        </div>

        {showAdvanced && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3 pt-2 border-t border-border">
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Snapshot date (opcional)</span>
              <input
                type="text"
                placeholder="YYYY-MM-DD"
                className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
                value={pickForm.snapshot_date}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, snapshot_date: e.target.value }));
                }}
              />
            </label>

            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Min edge</span>
              <input
                type="number"
                step="0.01"
                className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
                value={pickForm.min_edge}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, min_edge: Number(e.target.value) }));
                }}
              />
            </label>

            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Min EV</span>
              <input
                type="number"
                step="0.01"
                className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
                value={pickForm.min_ev}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, min_ev: Number(e.target.value) }));
                }}
              />
            </label>

            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Min odds</span>
              <input
                type="number"
                step="0.1"
                className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
                value={pickForm.min_odds}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, min_odds: Number(e.target.value) }));
                }}
              />
            </label>

            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Max odds</span>
              <input
                type="number"
                step="0.1"
                className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
                value={pickForm.max_odds}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, max_odds: Number(e.target.value) }));
                }}
              />
            </label>

            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Max bets/fixture</span>
              <input
                type="number"
                min={1}
                step={1}
                className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
                value={pickForm.max_bets_per_fixture}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, max_bets_per_fixture: Number(e.target.value) }));
                }}
              />
            </label>

            <label className="flex items-center gap-2 text-sm text-muted-foreground mt-6">
              <input
                type="checkbox"
                checked={pickForm.only_complete_baseline}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, only_complete_baseline: e.target.checked }));
                }}
              />
              only_complete_baseline
            </label>

            <label className="flex items-center gap-2 text-sm text-muted-foreground mt-6">
              <input
                type="checkbox"
                checked={pickForm.include_incomplete}
                onChange={(e) => {
                  setPickForm((prev) => ({ ...prev, include_incomplete: e.target.checked }));
                }}
              />
              include_incomplete
            </label>
          </div>
        )}
      </section>

      {error && (
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      {pickResult && (
        <div className="bg-ring/10 border border-ring/30 rounded-xl p-3 text-sm text-foreground">
          Simulaciones creadas: {pickResult.picked_rows_inserted}. Snapshot: {pickResult.snapshot_date_used}. Candidatos
          vistos: {pickResult.candidates_seen}.
        </div>
      )}

      {settleCount != null && (
        <div className="bg-primary/10 border border-primary/30 rounded-xl p-3 text-sm text-primary">
          Simulaciones liquidadas: {settleCount}
          {clvUpdated != null ? ` | CLV actualizado: ${clvUpdated}` : ""}
        </div>
      )}

      <section className="bg-muted border border-border rounded-2xl p-4">
        <h2 className="text-foreground font-semibold mb-3">Scoreboard</h2>
        {loading ? (
          <p className="text-muted-foreground">Cargando resumen...</p>
        ) : !summary ? (
          <p className="text-muted-foreground">No hay datos de simulacion.</p>
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3">
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Total simulaciones</div>
              <div className="text-foreground font-bold">{summary.total_bets}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Pendientes</div>
              <div className="text-foreground font-bold">{summary.pending}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Ganadas</div>
              <div className="text-primary font-bold">{summary.wins}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Perdidas</div>
              <div className="text-destructive font-bold">{summary.losses}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Tasa de exito</div>
              <div className="text-foreground font-bold">{formatPct(summary.win_rate)}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Retorno neto</div>
              <div className="text-foreground font-bold">{formatNum(summary.roi_sum, 4)}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3 border border-border">
              <div className="text-xs text-muted-foreground">Retorno medio</div>
              <div className="text-foreground font-bold">{formatNum(summary.roi_avg, 4)}</div>
            </div>
          </div>
        )}
      </section>

      <section className="bg-muted border border-border rounded-2xl p-4 overflow-x-auto">
        <h2 className="text-foreground font-semibold mb-3">Ultimas simulaciones</h2>
        <table className="w-full min-w-[980px] text-sm">
          <thead>
            <tr className="text-left text-muted-foreground border-b border-border">
              <th className="py-2 pr-3">Fecha</th>
              <th className="py-2 pr-3">Partido</th>
              <th className="py-2 pr-3">Mercado</th>
              <th className="py-2 pr-3">Seleccion</th>
              <th className="py-2 pr-3 text-right">Cuota</th>
              <th className="py-2 pr-3">Resultado</th>
              <th className="py-2 pr-3 text-right">Retorno</th>
              <th className="py-2 pr-3">Explicacion</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td colSpan={8} className="py-6 text-center text-muted-foreground">
                  Cargando simulaciones...
                </td>
              </tr>
            )}
            {!loading &&
              betItems.map((bet) => (
                <tr key={bet.id} className="border-b border-border align-top">
                  <td className="py-2 pr-3 text-muted-foreground">{formatDate(bet.picked_at_utc)}</td>
                  <td className="py-2 pr-3 text-foreground">#{bet.fixture_id}</td>
                  <td className="py-2 pr-3 text-foreground">{bet.market_id} - {bet.market_name}</td>
                  <td className="py-2 pr-3 text-foreground">{bet.selection}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(bet.odd_exec, 2)}</td>
                  <td className={`py-2 pr-3 font-medium ${resultClass(bet.result)}`}>{resultLabel(bet.result)}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(bet.roi, 4)}</td>
                  <td className="py-2 pr-3 text-xs text-foreground max-w-[420px]">
                    {humanizeSignalNote(bet.note)}
                  </td>
                </tr>
              ))}
            {!loading && betItems.length === 0 && (
              <tr>
                <td colSpan={8} className="py-6 text-center text-muted-foreground">
                  No hay simulaciones todavia. Usa "Generar simulacion" para empezar.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="bg-muted border border-border rounded-2xl p-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-foreground font-semibold">Panel tecnico (avanzado)</h2>
          <button
            type="button"
            className="text-sm text-primary hover:text-primary/80"
            onClick={() => setShowTechnical((prev) => !prev)}
          >
            {showTechnical ? "Ocultar" : "Mostrar"}
          </button>
        </div>

        {showTechnical && (
          <div className="space-y-4 mt-4">
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              <section className="bg-secondary border border-border rounded-xl p-3 overflow-x-auto">
                <h3 className="text-foreground font-medium mb-2">Breakdown por mercado</h3>
                <table className="w-full text-sm min-w-[420px]">
                  <thead>
                    <tr className="text-left text-muted-foreground border-b border-border">
                      <th className="py-2 pr-3">Mercado</th>
                      <th className="py-2 pr-3 text-right">n</th>
                      <th className="py-2 pr-3 text-right">Wins</th>
                      <th className="py-2 pr-3 text-right">Losses</th>
                      <th className="py-2 pr-3 text-right">ROI sum</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(summary?.breakdown_by_market ?? []).map((row) => (
                      <tr key={`${row.market_id}-${row.market_name}`} className="border-b border-border">
                        <td className="py-2 pr-3 text-foreground">{row.market_id} - {row.market_name}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{row.n}</td>
                        <td className="py-2 pr-3 text-right text-primary">{row.wins}</td>
                        <td className="py-2 pr-3 text-right text-destructive">{row.losses}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{formatNum(row.roi_sum, 4)}</td>
                      </tr>
                    ))}
                    {!loading && (summary?.breakdown_by_market ?? []).length === 0 && (
                      <tr>
                        <td colSpan={5} className="py-4 text-center text-muted-foreground">
                          Sin datos por mercado.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </section>

              <section className="bg-secondary border border-border rounded-xl p-3 overflow-x-auto">
                <h3 className="text-foreground font-medium mb-2">Breakdown por bookmaker</h3>
                <table className="w-full text-sm min-w-[360px]">
                  <thead>
                    <tr className="text-left text-muted-foreground border-b border-border">
                      <th className="py-2 pr-3">Bookmaker</th>
                      <th className="py-2 pr-3 text-right">n</th>
                      <th className="py-2 pr-3 text-right">ROI sum</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(summary?.breakdown_by_book ?? []).map((row) => (
                      <tr key={`${row.bookmaker_exec_id}-${row.bookmaker_exec_name}`} className="border-b border-border">
                        <td className="py-2 pr-3 text-foreground">
                          {row.bookmaker_exec_id} - {row.bookmaker_exec_name}
                        </td>
                        <td className="py-2 pr-3 text-right text-foreground">{row.n}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{formatNum(row.roi_sum, 4)}</td>
                      </tr>
                    ))}
                    {!loading && (summary?.breakdown_by_book ?? []).length === 0 && (
                      <tr>
                        <td colSpan={3} className="py-4 text-center text-muted-foreground">
                          Sin datos por bookmaker.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </section>
            </div>

            <section className="bg-secondary border border-border rounded-xl p-3">
              <h3 className="text-foreground font-medium mb-2">Calibration report</h3>
              {!calibration || calibration.n_samples === 0 ? (
                <p className="text-sm text-muted-foreground">
                  {loading ? "Cargando..." : "Sin muestras liquidadas con probabilidad aun."}
                </p>
              ) : (
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                  <div className="bg-background rounded-lg p-3 border border-border">
                    <div className="text-xs text-muted-foreground">Muestras</div>
                    <div className="text-foreground font-bold">{calibration.n_samples}</div>
                  </div>
                  <div className="bg-background rounded-lg p-3 border border-border">
                    <div className="text-xs text-muted-foreground">Brier</div>
                    <div className="text-foreground font-bold">{formatNum(calibration.brier_score, 4)}</div>
                  </div>
                  <div className="bg-background rounded-lg p-3 border border-border">
                    <div className="text-xs text-muted-foreground">Log loss</div>
                    <div className="text-foreground font-bold">{formatNum(calibration.log_loss, 4)}</div>
                  </div>
                  <div className="bg-background rounded-lg p-3 border border-border">
                    <div className="text-xs text-muted-foreground">ECE</div>
                    <div className="text-foreground font-bold">{formatNum(calibration.ece, 4)}</div>
                  </div>
                </div>
              )}
            </section>

            <p className="text-xs text-muted-foreground">
              Apuestas liquidadas: {settledCount}. Usa este panel solo para diagnostico tecnico.
            </p>
          </div>
        )}
      </section>
    </div>
  );
};
