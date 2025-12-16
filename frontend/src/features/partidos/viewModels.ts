import type { PartidoResponse } from "../../types";

export type MatchStatus = "LIVE" | "SCHED" | "ENDED";

export interface TeamVM {
  name: string;
  short: string; // initials
}

export interface MatchVM {
  id: number;
  status: MatchStatus;
  timeDisplay: string;
  kickoff: Date | null;
  league: string;
  isLive: boolean;
  homeTeam: TeamVM;
  awayTeam: TeamVM;
  raw: PartidoResponse;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatDayLabel(d: Date): string {
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = MONTHS[d.getMonth()];
  return `${dd} ${mm}`;
}

export function formatTime(d: Date): string {
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

export function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const a = parts[0]?.[0] ?? "?";
  const b = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (a + b).toUpperCase();
}

export function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

export function toMatchVM(p: PartidoResponse, now: Date): MatchVM {
  const league = p.liga ?? "—";
  const kickoff = p.fecha ? new Date(p.fecha) : null;

  let status: MatchStatus = "SCHED";
  let timeDisplay = "—";
  let isLive = false;

  if (kickoff && !Number.isNaN(kickoff.getTime())) {
    const diffMin = Math.round((kickoff.getTime() - now.getTime()) / 60000); // kickoff - now
    // Heuristic window: from kickoff-0min to kickoff+110min is "LIVE"
    if (diffMin <= 0 && diffMin >= -110) {
      status = "LIVE";
      isLive = true;
      const liveMin = Math.min(110, Math.max(1, Math.abs(diffMin)));
      timeDisplay = `${liveMin}'`;
    } else if (diffMin > 0) {
      status = "SCHED";
      timeDisplay = formatTime(kickoff);
    } else {
      status = "ENDED";
      timeDisplay = "FT";
    }
  }

  return {
    id: p.id,
    status,
    timeDisplay,
    kickoff,
    league,
    isLive,
    homeTeam: { name: p.equipo_local, short: getInitials(p.equipo_local) },
    awayTeam: { name: p.equipo_visitante, short: getInitials(p.equipo_visitante) },
    raw: p,
  };
}
