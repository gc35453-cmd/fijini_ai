import React, { useEffect } from "react";
import { Activity, AlertTriangle, Clock, Zap } from "lucide-react";
import { useSystemStore } from "../../../stores/useSystemStore";

function timeAgo(isoString: string): string {
  const diff = Date.now() - new Date(isoString).getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 1) return "ahora";
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ${mins % 60}m`;
  return `${Math.floor(hrs / 24)}d`;
}

export const PipelinePulse: React.FC = () => {
  const { pipeline, isLoading, fetchPipelineStatus } = useSystemStore();

  useEffect(() => {
    fetchPipelineStatus();
  }, [fetchPipelineStatus]);

  if (isLoading && !pipeline) {
    return (
      <div className="panel-base rounded-[24px] px-5 py-3.5">
        <div className="flex items-center gap-3">
          <div className="h-2.5 w-2.5 animate-pulse rounded-full bg-muted-foreground/30" />
          <span className="text-xs text-muted-foreground tracking-wide">
            Conectando con la operación diaria...
          </span>
        </div>
      </div>
    );
  }

  if (!pipeline) {
    return (
      <div className="panel-base rounded-[24px] px-5 py-3.5">
        <div className="flex items-center gap-3">
          <div className="h-2.5 w-2.5 rounded-full bg-muted-foreground/30" />
          <span className="text-xs text-muted-foreground">Sin lectura operativa disponible</span>
        </div>
      </div>
    );
  }

  const lastRun = pipeline.latest_run;
  const isOk = lastRun?.status === "success";
  const isFailed = lastRun?.status === "failed";
  const isRunning = lastRun?.status === "running";
  const alertCount = pipeline.alerts.length;

  const statusColor = isOk
    ? "bg-emerald-400"
    : isFailed
      ? "bg-red-400"
      : isRunning
        ? "bg-amber-400"
        : "bg-muted-foreground/40";

  const statusLabel = isOk
    ? "En línea"
    : isFailed
      ? "Con incidencia"
      : isRunning
        ? "Procesando"
        : "Sin actividad";

  return (
    <div className="panel-base rounded-[24px] px-5 py-3.5">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex items-center gap-2.5">
          <div className="relative">
            <div className={`h-2.5 w-2.5 rounded-full ${statusColor}`} />
            {isRunning && (
              <div className="absolute inset-0 h-2.5 w-2.5 animate-ping rounded-full bg-amber-400/40" />
            )}
          </div>
          <span className="text-sm font-semibold tracking-tight">{statusLabel}</span>
        </div>

        <div className="hidden h-4 w-px bg-border/50 sm:block" />

        {lastRun?.finished_at_utc && (
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Clock className="h-3 w-3" />
            <span>
              Hace {timeAgo(lastRun.finished_at_utc)}
            </span>
          </div>
        )}

        {pipeline.matches_for_operating_day > 0 && (
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Zap className="h-3 w-3 text-primary" />
            <span className="font-mono">{pipeline.matches_for_operating_day}</span>
            <span>partidos hoy</span>
          </div>
        )}

        {pipeline.no_matches_for_operating_day && (
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground/60">
            <Activity className="h-3 w-3" />
            <span>Sin partidos para hoy</span>
          </div>
        )}

        <div className="flex-1" />

        {alertCount > 0 && (
          <div className="flex items-center gap-1.5 rounded-lg bg-amber-400/10 px-2.5 py-1 text-xs font-medium text-amber-400">
            <AlertTriangle className="h-3 w-3" />
            {alertCount} alerta{alertCount > 1 ? "s" : ""}
          </div>
        )}
      </div>
    </div>
  );
};
