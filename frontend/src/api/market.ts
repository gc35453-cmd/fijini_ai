import apiClient from "../lib/apiClient";

export interface MarketValueSignalItem {
  fixture_id: number;
  league_id: number;
  season: number;
  kickoff_utc: string | null;
  home_team: string | null;
  away_team: string | null;
  market_id: number;
  market_name: string;
  selection: string;
  bookmaker_ref_id: number;
  bookmaker_ref_name: string;
  bookmaker_exec_id: number;
  bookmaker_exec_name: string;
  odd_ref: number | null;
  odd_exec: number;
  p_ref_raw: number | null;
  p_ref_novig: number | null;
  fair_odds: number | null;
  edge: number | null;
  ev_market: number | null;
  status: string | null;
  goals_home: number | null;
  goals_away: number | null;
  outcome: number | null;
  note: string | null;
}

export interface MarketValueSignalsResponse {
  snapshot_date_used: string;
  count: number;
  items: MarketValueSignalItem[];
}

export interface MarketValueSignalsParams {
  snapshot_date?: string;
  market_id?: number;
  min_edge?: number;
  min_ev?: number;
  only_complete_baseline?: boolean;
  include_incomplete?: boolean;
  limit?: number;
}

export async function getMarketValueSignals(
  params: MarketValueSignalsParams,
): Promise<MarketValueSignalsResponse> {
  const { data } = await apiClient.get<MarketValueSignalsResponse>("/market/value-signals", {
    params,
  });
  return data;
}
