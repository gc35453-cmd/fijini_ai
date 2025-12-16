import type { AnalisisDetalle, AnalisisItem } from "../../types";

export type AnalisisCategory = "PRO" | "VALUE" | "DREAMER";

export function clamp01(v?: number | null): number {
  const n = typeof v === "number" && Number.isFinite(v) ? v : 0;
  return Math.min(1, Math.max(0, n));
}

export function pct(v01?: number | null, digits: number = 0): string {
  return `${(clamp01(v01) * 100).toFixed(digits)}%`;
}

export function formatDateTime(iso: string): { date: string; time: string } {
  const d = new Date(iso);
  const date = d.toLocaleDateString();
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return { date, time };
}

export function categoryFromConfianza(confianza?: number | null): AnalisisCategory {
  const c = clamp01(confianza);
  if (c >= 0.65) return "PRO";
  if (c >= 0.5) return "VALUE";
  return "DREAMER";
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const a = parts[0]?.[0] ?? "?";
  const b = parts.length > 1 ? parts[parts.length - 1]?.[0] ?? "" : "";
  return (a + b).toUpperCase();
}

export function safeText(v?: string | null, fallback: string = "—"): string {
  const s = (v ?? "").trim();
  return s.length ? s : fallback;
}

export interface AnalisisRowVM {
  id: number;
  iso: string;
  date: string;
  time: string;
  local: string;
  visitante: string;
  confianza01: number;
  kellyStake?: number | null;
  recomendacion: string;
  category: AnalisisCategory;
}

export function toRowVM(item: AnalisisItem): AnalisisRowVM {
  const { date, time } = formatDateTime(item.fecha);
  return {
    id: item.id,
    iso: item.fecha,
    date,
    time,
    local: item.local,
    visitante: item.visitante,
    confianza01: clamp01(item.confianza),
    kellyStake: item.kelly_stake ?? null,
    recomendacion: safeText(item.recomendacion),
    category: categoryFromConfianza(item.confianza),
  };
}

export interface StatsResumenResponse {
  total_analisis: number;
  analisis_recientes?: number;
  confianza_promedio: number;
  kelly_promedio: number;
  recomendaciones: Record<string, number>;
  top_equipos: { equipo: string; analisis: number }[];
}

export interface AnalisisDetailVM {
  id: number;
  equipoLocal: string;
  equipoVisitante: string;
  liga: string;
  fechaPartido: string;
  probLocal01: number;
  probEmpate01: number;
  probVisitante01: number;
  confianza01: number;
  kellyStake01: number;
  recomendacion: string;
}

export function toDetailVM(d: AnalisisDetalle): AnalisisDetailVM {
  return {
    id: d.id,
    equipoLocal: d.equipo_local,
    equipoVisitante: d.equipo_visitante,
    liga: d.partido_detalles?.liga ?? "Sin liga",
    fechaPartido: d.partido_detalles?.fecha_partido
      ? new Date(String(d.partido_detalles.fecha_partido)).toLocaleString()
      : "—",
    probLocal01: clamp01(d.probabilidad_local),
    probEmpate01: clamp01(d.probabilidad_empate),
    probVisitante01: clamp01(d.probabilidad_visitante),
    confianza01: clamp01(d.confianza),
    kellyStake01: clamp01(d.kelly_stake),
    recomendacion: safeText(d.recomendacion),
  };
}
