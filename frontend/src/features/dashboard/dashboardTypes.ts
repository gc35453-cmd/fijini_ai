export type AccentColor = "primary" | "accent-amber" | "accent-red" | "success";

export interface DashboardStatMetric {
  label: string;
  value: string;
  icon: string;
  subValue?: string;
  subIcon?: string;
  isPositive?: boolean;
  progress?: number; // 0-100
  highlightColor?: AccentColor;
}

export type DashboardCategoryType = "pro" | "valor" | "sonadoras";

export interface DashboardCategoryCard {
  title: string;
  count: number;
  subtitle: string;
  type: DashboardCategoryType;
  icon: string;
  tag: string;
}

export interface DashboardOpportunity {
  id: string;
  homeTeam: string;
  awayTeam: string;
  league: string;
  time: string;
  pick: string;
  odds: number;
  prob: number; // 0-100
  ev: number;
  stake: number; // currency
  unitPercent: number; // 0-100
  color: AccentColor;
}

export type DashboardResultState = "win" | "loss" | "pending";

export interface DashboardRecentItem {
  id: string;
  match: string;
  leagueShort: string;
  prediction: string;
  result: DashboardResultState;
  amount?: number;
}
