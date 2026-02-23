import type { PipelineRun } from "../../api/pipeline.js";

export const isPipelineRunActive = (status: PipelineRun["status"]): boolean =>
  status === "pending" || status === "running";

export function findActivePipelineRun(runs: PipelineRun[]): PipelineRun | null {
  return runs.find((run) => isPipelineRunActive(run.status)) ?? null;
}

export const pipelineStatusLabel = (status: PipelineRun["status"]): string => {
  if (status === "pending") return "PENDIENTE";
  if (status === "running") return "EJECUTANDO";
  if (status === "success") return "OK";
  return "ERROR";
};

export const pipelineStatusClass = (status: PipelineRun["status"]): string => {
  if (status === "pending") return "text-amber-400";
  if (status === "running") return "text-primary";
  if (status === "success") return "text-primary";
  return "text-destructive";
};

export function shouldDisablePipelineActions(params: {
  pipelineActionRunning: boolean;
  pipelineRunInProgress: boolean;
}): boolean {
  return Boolean(params.pipelineActionRunning || params.pipelineRunInProgress);
}

export function buildPipelineEnqueueMessage(run: PipelineRun): string {
  if (run.reused) {
    return `Ya existe una corrida activa para ${run.operating_day_utc}. Se reutilizo run #${run.id}.`;
  }
  return `Corrida #${run.id} encolada para ${run.operating_day_utc}${run.dry_run ? " (dry-run)" : ""}.`;
}

export function resolvePipelineCompletionFeedback(run: PipelineRun): {
  message: string | null;
  error: string | null;
  shouldReload: boolean;
} {
  if (run.status === "success") {
    return {
      message: `Corrida #${run.id} finalizada correctamente.`,
      error: null,
      shouldReload: true,
    };
  }
  if (run.status === "failed") {
    return {
      message: null,
      error: run.error_message || `Corrida #${run.id} finalizo con error.`,
      shouldReload: true,
    };
  }
  return {
    message: null,
    error: null,
    shouldReload: false,
  };
}
