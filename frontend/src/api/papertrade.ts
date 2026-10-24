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
  clv_updated?: number | null;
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
  home_team_logo: string | null;
  away_team_logo: string | null;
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

// ---------------------------------------------------------------------------
// Performance metrics (CLV, beat-the-close, ROI by market)
// ---------------------------------------------------------------------------

export interface PerformanceMarketBreakdown {
  market_id: number;
  market_name: string;
  total_bets: number;
  settled: number;
  wins: number;
  winrate: number | null;
  roi_sum: number;
  roi_avg: number | null;
  avg_clv: number | null;
  beat_close_rate: number | null;
  clv_sample_size: number;
  avg_edge: number | null;
  avg_stake: number | null;
}

export interface PerformanceOverall {
  total_bets: number;
  settled_bets: number;
  wins: number;
  roi_sum: number;
  roi_avg: number;
  winrate: number;
  avg_clv: number;
  beat_close_rate: number;
}

export interface PerformanceLeagueBreakdown {
  league_id: number;
  total_bets: number;
  settled: number;
  wins: number;
  winrate: number | null;
  roi_sum: number;
  roi_avg: number | null;
  avg_clv: number | null;
  beat_close_rate: number | null;
  clv_sample_size: number;
}

export interface PapertradePerformanceResponse {
  overall: PerformanceOverall;
  by_market: PerformanceMarketBreakdown[];
  by_league: PerformanceLeagueBreakdown[];
}

export async function papertradePerformance(
  market_id?: number,
): Promise<PapertradePerformanceResponse> {
  const { data } = await apiClient.get<PapertradePerformanceResponse>("/papertrade/performance", {
    params: market_id != null ? { market_id } : undefined,
  });
  return data;
}

// ---------------------------------------------------------------------------
// Calibration report (Brier, ECE, reliability diagram data)
// ---------------------------------------------------------------------------

export interface CalibrationBucket {
  bucket: string;
  n: number;
  mean_predicted: number;
  observed_rate: number;
  calibration_error: number;
}

export interface CalibrationMarketMetrics {
  n: number;
  brier_score: number | null;
  log_loss: number | null;
}

export interface CalibrationReportResponse {
  n_samples: number;
  brier_score: number | null;
  log_loss: number | null;
  ece: number | null;
  buckets: CalibrationBucket[];
  by_market: Record<string, CalibrationMarketMetrics>;
}

export async function papertradeCalibrationReport(
  market_id?: number,
): Promise<CalibrationReportResponse> {
  const { data } = await apiClient.get<CalibrationReportResponse>("/papertrade/calibration-report", {
    params: market_id != null ? { market_id } : undefined,
  });
  return data;
}

// ---------------------------------------------------------------------------
// Bankroll (EUR compounding, growth curve, progress)
// ---------------------------------------------------------------------------

export interface BankrollState {
  current_eur: number;
  initial_eur: number;
  target_eur: number;
  progress_pct: number;
  return_pct: number;
  is_ruined: boolean;
  total_staked_eur: number;
  total_profit_eur: number;
  max_drawdown_pct: number;
}

export interface GrowthPoint {
  ts: string;
  balance: number;
  event: string;
}

export interface BankrollResponse {
  bankroll: BankrollState;
  growth_curve: GrowthPoint[];
}

export async function papertradeBankroll(): Promise<BankrollResponse> {
  const { data } = await apiClient.get<BankrollResponse>("/papertrade/bankroll");
  return data;
}

// ---------------------------------------------------------------------------
// Execution confirmation (pending bets, confirm/skip)
// ---------------------------------------------------------------------------

export interface PendingBet {
  id: number;
  fixture_id: number;
  market_id: number;
  selection: string;
  odd_exec: number;
  stake: number;
  stake_eur: number | null;
  created_at_utc: string;
  execution_status: string;
  home_team: string | null;
  away_team: string | null;
  kickoff_utc: string | null;
  odds_age_hours: number | null;
  odds_stale: boolean;
}

export async function papertradePendingBets(): Promise<PendingBet[]> {
  const { data } = await apiClient.get<PendingBet[]>("/papertrade/bets/pending-execution");
  return data;
}

export async function papertradeConfirmBet(betId: number, executedOdds: number): Promise<void> {
  await apiClient.post(`/papertrade/bets/${betId}/confirm`, null, { params: { executed_odds: executedOdds } });
}

export async function papertradeSkipBet(betId: number): Promise<void> {
  await apiClient.post(`/papertrade/bets/${betId}/skip`);
}

// ---------------------------------------------------------------------------
// Value report (ML probabilities, edges, fair odds per selection)
// ---------------------------------------------------------------------------

export interface ValueReportItem {
  odds_snapshot_id: number;
  fixture_id: number;
  market_id: number;
  line: number | null;
  selection_key: string;
  provider_selection: string;
  bookmaker_id: number;
  captured_at_utc: string;
  source: string;
  is_closing: boolean;
  odds: number;
  implied_prob: number | null;
  overround: number | null;
  devig_prob: number | null;
  model_prob: number | null;
  ev: number | null;
  decision: boolean;
  reason: string;
}

export interface ValueReportWarning {
  fixture_id: number;
  market_id: number;
  line: string | null;
  reason: string;
  required_selection_count?: number;
  closing_selection_count?: number;
  non_closing_selection_count?: number;
}

export interface ValueReportResponse {
  fixture_id: number;
  bookmaker_id: number;
  source: string;
  prefer_is_closing: boolean;
  chosen_is_closing: boolean | null;
  as_of_captured_at_utc: string | null;
  min_prob: number;
  count: number;
  warnings: ValueReportWarning[];
  items: ValueReportItem[];
}

export async function papertradeValueReport(
  fixture_id: number,
  bookmaker_id = 11,
): Promise<ValueReportResponse> {
  const { data } = await apiClient.get<ValueReportResponse>("/papertrade/value-report", {
    params: { fixture_id, bookmaker_id },
  });
  return data;
}
