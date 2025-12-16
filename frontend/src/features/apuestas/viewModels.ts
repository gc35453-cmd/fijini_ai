import type { ApuestaRecomendada } from "../../types";

export type BetType = "PRO" | "VALUE" | "DREAMER";

export interface TeamVM {
  name: string;
  initials: string;
  logo?: string; // optional (future)
}

export interface OpportunityVM {
  id: string;
  league: string;
  time: string;
  homeTeam: TeamVM;
  awayTeam: TeamVM;
  type: BetType;
  pick: string;
  odds: number;
  impliedProbability: number; // 0-100
  aiProb: number; // 0-100
  ev: number; // percentage (e.g., 12.4)
  reasoning: string;
  confidence: number; // 0-100
  stakePercent: number; // 0-100 (e.g., 1.0 means 1% of bankroll)
  stakeAmount: number; // absolute currency based on bankroll
  chartData: { time: number; value: number }[];
  openingOdds: number;

  raw: ApuestaRecomendada;
}

function clamp(n: number, min: number, max: number) {
  return Math.max(min, Math.min(max, n));
}

export function splitPartido(partido: string): { home: string; away: string } {
  const s = (partido ?? "").trim();
  const candidates = [
    /\s+vs\.?\s+/i,
    /\s+v\.?\s+/i,
    /\s+-\s+/i,
    /\s+–\s+/i,
  ];

  for (const re of candidates) {
    const parts = s.split(re).map((x) => x.trim()).filter(Boolean);
    if (parts.length === 2) return { home: parts[0], away: parts[1] };
  }

  // Fallback: try splitting by " vs " literal
  if (s.includes(" vs ")) {
    const [home, away] = s.split(" vs ");
    if (home && away) return { home: home.trim(), away: away.trim() };
  }

  return { home: s || "Local", away: "Visitante" };
}

export function initialsOf(name: string): string {
  const cleaned = (name ?? "").trim();
  if (!cleaned) return "?";
  const words = cleaned.split(/\s+/).filter(Boolean);
  const letters = words.slice(0, 2).map((w) => w[0]?.toUpperCase()).filter(Boolean);
  return letters.join("") || cleaned[0].toUpperCase();
}

export function categoryToType(categoria?: string): BetType {
  switch ((categoria ?? "").toLowerCase()) {
    case "pro":
      return "PRO";
    case "valor":
      return "VALUE";
    case "sonadora":
      return "DREAMER";
    default:
      return "VALUE";
  }
}

export function formatTodayShort(): string {
  try {
    return new Date().toLocaleDateString("es-AR", {
      weekday: "short",
      year: "numeric",
      month: "short",
      day: "2-digit",
    });
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

export function buildOpportunityVM(
  raw: ApuestaRecomendada,
  inferredType: BetType,
  bankroll: number,
): OpportunityVM {
  const { home, away } = splitPartido(raw.partido);

  const odds = Number(raw.cuota ?? 0);
  const aiProb = clamp(Math.round(Number(raw.probabilidad ?? 0) * 100), 0, 100);
  const impliedProbability = odds > 0 ? clamp(Math.round((1 / odds) * 1000) / 10, 0, 100) : 0;

  const evUnit = typeof raw.ev === "number" ? raw.ev : (Number(raw.probabilidad ?? 0) * odds - 1);
  const evPct = Math.round(evUnit * 1000) / 10; // 1 decimal

  const stakePercent = typeof raw.stake_sugerido === "number" ? raw.stake_sugerido : inferredType === "PRO" ? 1.0 : inferredType === "VALUE" ? 0.75 : 0.25;
  const stakeAmount = bankroll > 0 ? Math.round((bankroll * stakePercent) / 100) : 0;

  // Simple, transparent synthetic chart: opening -> current in 6-8 steps.
  const openingDelta = inferredType === "PRO" ? 0.15 : inferredType === "VALUE" ? -0.1 : 0.4;
  const openingOdds = clamp(Math.round((odds + openingDelta) * 100) / 100, 1.01, 999);
  const points = 8;
  const chartData = Array.from({ length: points }, (_, i) => {
    const t = i + 1;
    const ratio = i / (points - 1);
    const value = openingOdds + (odds - openingOdds) * ratio;
    return { time: t, value: Math.round(value * 100) / 100 };
  });

  const confidence = clamp(
    inferredType === "PRO" ? aiProb + 15 : inferredType === "VALUE" ? aiProb + 5 : aiProb - 10,
    10,
    99,
  );

  const reasoning =
    `Mercado: ${raw.mercado}.\n` +
    `Pick: ${raw.pick}.\n` +
    `Categoría: ${(raw.categoria ?? inferredType).toString()} (riesgo: ${raw.riesgo ?? "—"}).\n` +
    `Fuente: ${raw.origen ?? "—"}.`;

  return {
    id: String(raw.id),
    league: raw.liga ?? "—",
    time: "—",
    homeTeam: { name: home, initials: initialsOf(home) },
    awayTeam: { name: away, initials: initialsOf(away) },
    type: inferredType,
    pick: raw.pick,
    odds,
    impliedProbability,
    aiProb,
    ev: evPct,
    reasoning,
    confidence,
    stakePercent,
    stakeAmount,
    chartData,
    openingOdds,
    raw,
  };
}
