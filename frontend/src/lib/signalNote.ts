export function humanizeSignalNote(note: string | null | undefined): string {
  const raw = String(note ?? "").trim();
  if (!raw) {
    return "Señal válida según los filtros activos.";
  }

  const lower = raw.toLowerCase();
  const messages: string[] = [];

  if (lower.includes("recommend:")) {
    messages.push("Recomendada por valor esperado positivo.");
  } else if (lower.includes("reject:")) {
    messages.push("No recomendada por reglas de riesgo.");
  }

  if (lower.includes("model_source=calibrated_b2")) {
    messages.push("Probabilidad estimada con modelo calibrado.");
  } else if (lower.includes("model_source=baseline_bookmaker_4")) {
    messages.push("Probabilidad basada en referencia de mercado.");
  } else if (lower.includes("model_source=heuristic_fallback")) {
    messages.push("Estimación de respaldo heurística.");
  }

  if (messages.length === 0) {
    messages.push("Señal generada por el motor de valor esperado.");
  }

  return messages.join(" ");
}
