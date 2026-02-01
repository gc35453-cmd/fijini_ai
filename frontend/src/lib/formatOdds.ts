export type OddsFormat = "decimal" | "fractional" | "american";

function gcd(a: number, b: number): number {
  let x = Math.abs(a);
  let y = Math.abs(b);
  while (y !== 0) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

function toFraction(value: number, maxDenominator = 20): string {
  if (value <= 0) return "0/1";

  let bestNumerator = 0;
  let bestDenominator = 1;
  let bestError = Number.POSITIVE_INFINITY;

  for (let denom = 1; denom <= maxDenominator; denom += 1) {
    const numerator = Math.round(value * denom);
    const approx = numerator / denom;
    const error = Math.abs(value - approx);

    if (error < bestError) {
      bestError = error;
      bestNumerator = numerator;
      bestDenominator = denom;
    }
  }

  if (bestNumerator === 0) return "0/1";

  const divisor = gcd(bestNumerator, bestDenominator);
  return `${bestNumerator / divisor}/${bestDenominator / divisor}`;
}

export function formatOdds(odds: number, format: OddsFormat): string {
  if (!Number.isFinite(odds)) return "—";

  switch (format) {
    case "american": {
      if (odds >= 2) return `+${Math.round((odds - 1) * 100)}`;
      if (odds > 1) return `-${Math.round(100 / (odds - 1))}`;
      return odds.toFixed(2);
    }
    case "fractional":
      return toFraction(odds - 1);
    case "decimal":
    default:
      return odds.toFixed(2);
  }
}
