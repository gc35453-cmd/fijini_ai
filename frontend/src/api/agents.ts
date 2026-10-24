import apiClient from "../lib/apiClient";

// ---------------------------------------------------------------------------
// Types matching backend/agents/schemas.py
// ---------------------------------------------------------------------------

export type AgentRole = "FormAgent" | "TacticalAgent" | "MarketAgent" | "HistoricalAgent" | "CalibrationAgent" | "ContextAgent";

export interface ContextInsight {
  rationale: string;
  probability_adjustment: number;
  confidence: number;
  sources: string[];
}

export interface ConsensusResult {
  match_id: string;
  market_id: number;
  consensus_probability: number;
  is_bet_recommended: boolean;
  kelly_fraction: number;
  rationale: string;
  impact_matrix: Record<string, number>;
  escalated: boolean;
  context_insight: ContextInsight | null;
  participating_agents: AgentRole[];
  timestamp: string;
}

export interface NoBetSignal {
  match_id: string;
  market_id: number;
  reason: string;
  agent_predictions: Record<string, number>;
}

export type AgentPredictionResponse = ConsensusResult | NoBetSignal;

export function isConsensusResult(r: AgentPredictionResponse): r is ConsensusResult {
  return "consensus_probability" in r;
}

// ---------------------------------------------------------------------------
// Types for agent_predictions_log (historical, from DB)
// ---------------------------------------------------------------------------

export interface AgentLogEntry {
  id: number;
  fixture_id: number;
  market_id: number;
  agent_id: string;
  prediction: number;
  confidence: number;
  anomaly_flag: boolean;
  metadata_json: string | null;
  created_at: string;
}

export interface AgentLogResponse {
  fixture_id: number;
  entries: AgentLogEntry[];
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

/** Run live multi-agent debate (5-15s latency). */
export async function agentPredict(
  matchId: number,
  marketId: number,
  decimalOdds: number,
  skipContext = false,
): Promise<AgentPredictionResponse> {
  const { data } = await apiClient.get<AgentPredictionResponse>(
    `/agents/predict/${matchId}`,
    { params: { market_id: marketId, decimal_odds: decimalOdds, skip_context: skipContext } },
  );
  return data;
}

/** Fetch historical agent predictions from agent_predictions_log table. */
export async function agentLog(fixtureId: number): Promise<AgentLogResponse> {
  const { data } = await apiClient.get<AgentLogResponse>(`/agents/log/${fixtureId}`);
  return data;
}
