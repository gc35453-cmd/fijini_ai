import type { MatchStatus, MatchVM } from "./viewModels.js";
import { isIncidentStatus } from "./viewModels.js";

export type StatusFilter = "SCHED" | "LIVE" | "ENDED" | "INCIDENT";

export function resolveEffectiveOperatingDay(
  operatingDayUtc: string,
  statusFilter: StatusFilter,
  todayUtc: string,
): string {
  if (statusFilter === "LIVE" || statusFilter === "ENDED") {
    return todayUtc;
  }
  return operatingDayUtc;
}

function matchStatusAllowed(matchStatus: MatchStatus, statusFilter: StatusFilter): boolean {
  if (statusFilter === "INCIDENT") return isIncidentStatus(matchStatus);
  return matchStatus === statusFilter;
}

function matchesSearch(match: MatchVM, search: string): boolean {
  const query = search.trim().toLowerCase();
  if (!query) return true;
  const hay = [
    match.homeTeam.name,
    match.awayTeam.name,
    match.league,
    String(match.raw.match_id ?? ""),
    String(match.id),
    String(match.providerStatus ?? ""),
  ]
    .join(" ")
    .toLowerCase();
  return hay.includes(query);
}

function compareMatches(a: MatchVM, b: MatchVM): number {
  const priority = (status: MatchStatus): number => {
    if (status === "LIVE") return 0;
    if (status === "SCHED") return 1;
    if (isIncidentStatus(status)) return 2;
    return 3;
  };
  const statusDiff = priority(a.status) - priority(b.status);
  if (statusDiff !== 0) return statusDiff;
  const timeA = a.kickoff ? a.kickoff.getTime() : Number.MAX_SAFE_INTEGER;
  const timeB = b.kickoff ? b.kickoff.getTime() : Number.MAX_SAFE_INTEGER;
  return timeA - timeB;
}

export function filterMatches(
  matches: MatchVM[],
  {
    operatingDayUtc,
    statusFilter,
    search,
  }: {
    operatingDayUtc: string;
    statusFilter: StatusFilter;
    search: string;
  },
): MatchVM[] {
  return matches
    .filter((match) => match.operatingDayUtc === operatingDayUtc)
    .filter((match) => matchStatusAllowed(match.status, statusFilter))
    .filter((match) => matchesSearch(match, search))
    .sort(compareMatches);
}
