import apiClient from "../lib/apiClient";

export interface PapertradePickParams {
  snapshot_date?: string;
  market_id?: number | null;
  min_edge?: number;
  min_ev?: number;
  only_complete_baseline?: boolean;
  include_incomplete?: boolean;
  limit?: number;
  min_odds?: number;
  max_odds?: number;
  max_bets_per_fixture?: number;
}

export interface PapertradePickResponse {
  snapshot_date_used: string;
  candidates_seen: number;
  skipped_incomplete: number;
  picked_rows_inserted: number;
  skipped_existing: number;
  skipped_correlated: number;
}

export interface PapertradeSettleResponse {
  settled_count: number;
  clv_updated: number;
}

export interface PapertradeSummaryByMarket {
  market_id: number;
  market_name: string;
  n: number;
  wins: number;
  losses: number;
  roi_sum: number;
}

export interface PapertradeSummaryByBook {
  bookmaker_exec_id: number;
  bookmaker_exec_name: string;
  n: number;
  roi_sum: number;
}

export interface PapertradeSummaryResponse {
  total_bets: number;
  pending: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  roi_sum: number;
  roi_avg: number | null;
  breakdown_by_market: PapertradeSummaryByMarket[];
  breakdown_by_book: PapertradeSummaryByBook[];
}

export interface PapertradeBetRow {
  id: number;
  snapshot_date: string;
  fixture_id: number;
  market_id: number;
  market_name: string;
  selection: string;
  bookmaker_exec_id: number;
  bookmaker_exec_name: string;
  odd_exec: number;
  fair_odds: number | null;
  edge: number | null;
  ev_market: number | null;
  kickoff_utc: string | null;
  status_at_pick: string | null;
  picked_at_utc: string;
  settled_at_utc: string | null;
  result: number | null;
  roi: number | null;
  note: string | null;
  stake: number | null;
  closing_odds: number | null;
  clv: number | null;
  closing_captured_at_utc: string | null;
  home_team: string | null;
  away_team: string | null;
  league_id: number | null;
}

export interface PapertradeListParams {
  snapshot_date?: string;
  market_id?: number;
  result?: "pending" | "win" | "loss";
  limit?: number;
  offset?: number;
}

export interface PapertradeListResponse {
  count: number;
  items: PapertradeBetRow[];
}

export async function papertradePick(
  params: PapertradePickParams,
): Promise<PapertradePickResponse> {
  const { data } = await apiClient.post<PapertradePickResponse>("/papertrade/pick", params);
  return data;
}

export async function papertradeSettle(): Promise<PapertradeSettleResponse> {
  const { data } = await apiClient.post<PapertradeSettleResponse>("/papertrade/settle");
  return data;
}

export async function papertradeSummary(
  snapshot_date?: string,
): Promise<PapertradeSummaryResponse> {
  const { data } = await apiClient.get<PapertradeSummaryResponse>("/papertrade/summary", {
    params: snapshot_date ? { snapshot_date } : undefined,
  });
  return data;
}

export async function papertradeListBets(
  params: PapertradeListParams,
): Promise<PapertradeListResponse> {
  const { data } = await apiClient.get<PapertradeListResponse>("/papertrade/bets", { params });
  return data;
}
