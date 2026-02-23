import apiClient from "../lib/apiClient";

export type PipelineRunStatus = "pending" | "running" | "success" | "failed";

export interface PipelineRun {
  id: number;
  operating_day_utc: string;
  status: PipelineRunStatus;
  trigger_source: string;
  requested_by?: string | null;
  dry_run: boolean;
  created_at_utc: string;
  started_at_utc?: string | null;
  finished_at_utc?: string | null;
  updated_at_utc: string;
  error_message?: string | null;
  summary: Record<string, any>;
  logs: Array<Record<string, any>>;
  reused?: boolean;
}

export interface PipelineRunsListResponse {
  count: number;
  items: PipelineRun[];
}

export interface PipelineRunCreateRequest {
  operating_day_utc?: string;
  dry_run?: boolean;
  force?: boolean;
}

export interface PipelineObservabilityResponse {
  timestamp_utc: string;
  operating_day_utc: string;
  latest_run: PipelineRun | null;
  stale_fixtures_results: {
    is_stale: boolean;
    threshold_minutes: number;
    last_updated_at_utc: string | null;
  };
  matches_for_operating_day: number;
  failed_runs_streak: number;
  no_matches_for_operating_day: boolean;
  failed_last_run: boolean;
  alerts: string[];
}

export interface PipelineSchedulerStatus {
  enabled: boolean;
  running: boolean;
  next_run_utc: string | null;
  timestamp_utc?: string;
}

export async function pipelineCreateRun(
  payload: PipelineRunCreateRequest,
): Promise<PipelineRun> {
  const { data } = await apiClient.post<PipelineRun>("/pipeline/runs", payload);
  return data;
}

export async function pipelineListRuns(
  params?: { limit?: number; offset?: number },
): Promise<PipelineRunsListResponse> {
  const { data } = await apiClient.get<PipelineRunsListResponse>("/pipeline/runs", { params });
  return data;
}

export async function pipelineGetRun(runId: number): Promise<PipelineRun> {
  const { data } = await apiClient.get<PipelineRun>(`/pipeline/runs/${runId}`);
  return data;
}

export async function pipelineGetObservability(
  stale_after_minutes = 180,
): Promise<PipelineObservabilityResponse> {
  const { data } = await apiClient.get<PipelineObservabilityResponse>("/pipeline/observability", {
    params: { stale_after_minutes },
  });
  return data;
}

export async function pipelineGetSchedulerStatus(): Promise<PipelineSchedulerStatus> {
  const { data } = await apiClient.get<PipelineSchedulerStatus>("/pipeline/scheduler");
  return data;
}
