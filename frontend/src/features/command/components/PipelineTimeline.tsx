import React from "react";
import {
  CheckCircle2,
  XCircle,
  Clock,
  Loader2,
  Circle,
} from "lucide-react";
import { useSystemStore } from "../../../stores/useSystemStore";

/**
 * The 12 ordered pipeline steps.
 * Keys must match what pipeline_runs_service stores in summary.steps.
 */
const PIPELINE_STEPS = [
  { key: "ingest", label: "Ingesta" },
  { key: "sync_partidos", label: "Partidos" },
  { key: "sync_odds", label: "Cuotas" },
  { key: "compute_signals", label: "Señales" },
  { key: "pick", label: "Picks" },
  { key: "sync_results_dry", label: "Res. dry" },
  { key: "sync_results_commit", label: "Resultado" },
  { key: "ingest_stats", label: "Stats" },
  { key: "settle", label: "Cierre" },
  { key: "capture_clv", label: "CLV" },
  { key: "check_calibration", label: "Calib." },
  { key: "cleanup", label: "Limp." },
] as const;

type StepStatus = "success" | "failed" | "skipped" | "running" | "pending";

interface StepData {
  status: StepStatus;
  duration_s?: number;
}

function getStepData(
  summary: Record<string, any> | undefined,
  key: string,
): StepData {
  if (!summary) return { status: "pending" };

  // summary.steps is an object keyed by step name
  const steps = summary.steps ?? summary;
  const step = steps[key];

  if (!step) return { status: "pending" };

  if (typeof step === "string") {
    return { status: step as StepStatus };
  }

  return {
    status: (step.status ?? step.result ?? "pending") as StepStatus,
    duration_s: step.duration_s ?? step.duration,
  };
}

function StepIcon({ status }: { status: StepStatus }) {
  switch (status) {
    case "success":
      return <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />;
    case "failed":
      return <XCircle className="h-3.5 w-3.5 text-red-400" />;
    case "skipped":
      return <Clock className="h-3.5 w-3.5 text-muted-foreground/40" />;
    case "running":
      return <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-400" />;
    default:
      return <Circle className="h-3 w-3 text-muted-foreground/20" />;
  }
}

function formatDuration(seconds: number | undefined): string {
  if (seconds == null) return "";
  if (seconds < 1) return "<1s";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  return `${Math.floor(seconds / 60)}m${Math.round(seconds % 60)}s`;
}

export const PipelineTimeline: React.FC = () => {
  const { pipeline } = useSystemStore();
  const lastRun = pipeline?.latest_run;

  if (!lastRun) {
    return (
      <div className="panel-analytic rounded-[24px] p-5">
        <h3 className="mb-4 text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          Secuencia operativa
        </h3>
        <p className="text-xs text-muted-foreground/50">
          Todavía no hay ejecuciones registradas.
        </p>
      </div>
    );
  }

  return (
    <div className="panel-analytic rounded-[24px] p-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          Secuencia operativa
        </h3>
        {lastRun.finished_at_utc && (
          <span className="font-mono text-[10px] text-muted-foreground/50">
            {new Date(lastRun.finished_at_utc).toLocaleString()}
          </span>
        )}
      </div>

      {/* Horizontal scrollable timeline */}
      <div className="-mx-1 overflow-x-auto pb-1">
        <div className="flex items-start gap-0.5" style={{ minWidth: "max-content" }}>
          {PIPELINE_STEPS.map((step, i) => {
            const data = getStepData(lastRun.summary, step.key);
            const isLast = i === PIPELINE_STEPS.length - 1;

            const dotColor =
              data.status === "success"
                ? "bg-emerald-400/80"
                : data.status === "failed"
                  ? "bg-red-400/80"
                  : data.status === "running"
                    ? "bg-amber-400/80"
                    : data.status === "skipped"
                      ? "bg-muted-foreground/20"
                      : "bg-muted-foreground/10";

            const lineColor =
              data.status === "success"
                ? "bg-emerald-400/30"
                : data.status === "failed"
                  ? "bg-red-400/30"
                  : "bg-border/30";

            return (
              <div
                key={step.key}
                className="group flex flex-col items-center"
                style={{ width: "78px" }}
              >
                {/* Icon + connector line */}
                <div className="flex w-full items-center">
                  <div className="flex-1" />
                  <div className="relative flex h-7 w-7 items-center justify-center">
                    <div
                      className={`absolute inset-1.5 rounded-full ${dotColor} opacity-20 transition-opacity group-hover:opacity-40`}
                    />
                    <StepIcon status={data.status} />
                  </div>
                  {!isLast && (
                    <div className={`h-px flex-1 ${lineColor}`} />
                  )}
                  {isLast && <div className="flex-1" />}
                </div>

                {/* Label */}
                <span className="mt-1 text-center text-[9px] font-medium uppercase tracking-wider text-muted-foreground/60 group-hover:text-muted-foreground">
                  {step.label}
                </span>

                {/* Duration */}
                {data.duration_s != null && data.duration_s > 0 && (
                  <span className="font-mono text-[9px] text-muted-foreground/40">
                    {formatDuration(data.duration_s)}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
