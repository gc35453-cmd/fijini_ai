import type { PartidoResponse } from "../../types/index.js";

export type MatchStatus =
  | "LIVE"
  | "SCHED"
  | "ENDED"
  | "POSTPONED"
  | "SUSPENDED"
  | "CANCELLED"
  | "UNKNOWN";

export interface TeamVM {
  name: string;
  short: string; // initials
}

export interface MatchVM {
  id: number;
  status: MatchStatus;
  timeDisplay: string;
  kickoff: Date | null;
  kickoffUtc: string | null;
  operatingDayUtc: string | null;
  providerStatus: string | null;
  league: string;
  isLive: boolean;
  homeTeam: TeamVM;
  awayTeam: TeamVM;
  raw: PartidoResponse;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SCHEDULED_STATUSES = new Set(["NS", "TBD", "TBA"]);
const LIVE_STATUSES = new Set(["1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT"]);
const ENDED_STATUSES = new Set(["FT", "AET", "PEN"]);
const POSTPONED_STATUSES = new Set(["PST"]);
const SUSPENDED_STATUSES = new Set(["SUSP", "ABD"]);
const CANCELLED_STATUSES = new Set(["CANC", "AWD", "WO"]);

function normalizeIsoDay(value: string): string {
  return value.slice(0, 10);
}

export function utcTodayIsoDay(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}

export function shiftUtcIsoDay(value: string, deltaDays: number): string {
  const base = parseIsoDay(value) ?? new Date(`${utcTodayIsoDay()}T00:00:00.000Z`);
  const shifted = new Date(base.getTime() + deltaDays * 24 * 60 * 60 * 1000);
  return shifted.toISOString().slice(0, 10);
}

export function parseIsoDay(value: string): Date | null {
  const normalized = normalizeIsoDay(String(value || "").trim());
  if (!/^\d{4}-\d{2}-\d{2}$/.test(normalized)) return null;
  const parsed = new Date(`${normalized}T00:00:00.000Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

export function formatDayLabelFromIsoUtc(value: string): string {
  const parsed = parseIsoDay(value);
  if (!parsed) return value;
  const dd = String(parsed.getUTCDate()).padStart(2, "0");
  const mm = MONTHS[parsed.getUTCMonth()];
  return `${dd} ${mm}`;
}

export function formatTimeUtc(d: Date): string {
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

export function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const a = parts[0]?.[0] ?? "?";
  const b = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (a + b).toUpperCase();
}

function normalizeProviderStatus(value: string | null | undefined): string | null {
  const raw = String(value ?? "").trim().toUpperCase();
  return raw.length > 0 ? raw : null;
}

function classifyProviderStatus(value: string | null | undefined): MatchStatus {
  const status = normalizeProviderStatus(value);
  if (!status) return "UNKNOWN";
  if (LIVE_STATUSES.has(status)) return "LIVE";
  if (ENDED_STATUSES.has(status)) return "ENDED";
  if (SCHEDULED_STATUSES.has(status)) return "SCHED";
  if (POSTPONED_STATUSES.has(status)) return "POSTPONED";
  if (SUSPENDED_STATUSES.has(status)) return "SUSPENDED";
  if (CANCELLED_STATUSES.has(status)) return "CANCELLED";
  return "UNKNOWN";
}

function normalizeStatusCategory(value: string | null | undefined, providerStatus: string | null): MatchStatus {
  const raw = String(value ?? "").trim().toUpperCase();
  if (
    raw === "LIVE" ||
    raw === "SCHED" ||
    raw === "ENDED" ||
    raw === "POSTPONED" ||
    raw === "SUSPENDED" ||
    raw === "CANCELLED" ||
    raw === "UNKNOWN"
  ) {
    return raw;
  }
  return classifyProviderStatus(providerStatus);
}

function resolveOperatingDayUtc(kickoff: Date | null, explicitOperatingDay: string | null | undefined): string | null {
  const normalized = String(explicitOperatingDay ?? "").trim();
  if (normalized) return normalizeIsoDay(normalized);
  if (!kickoff) return null;
  return kickoff.toISOString().slice(0, 10);
}

export function isIncidentStatus(status: MatchStatus): boolean {
  return status === "POSTPONED" || status === "SUSPENDED" || status === "CANCELLED" || status === "UNKNOWN";
}

export function formatStatusBadgeText(status: MatchStatus, providerStatus: string | null): string {
  if (status === "LIVE") return "LIVE";
  if (status === "ENDED") return providerStatus === "FT" || !providerStatus ? "FT" : providerStatus;
  if (status === "SCHED") return "SCHED";
  if (status === "POSTPONED") return "PST";
  if (status === "SUSPENDED") return "SUSP";
  if (status === "CANCELLED") return "CANC";
  return providerStatus ?? "UNK";
}

export function toMatchVM(p: PartidoResponse): MatchVM {
  const league = p.liga ?? "—";
  const kickoffSource = p.kickoff_utc ?? p.fecha;
  const kickoff = kickoffSource ? new Date(kickoffSource) : null;
  const kickoffValid = kickoff != null && !Number.isNaN(kickoff.getTime());
  const kickoffDate = kickoffValid ? kickoff : null;
  const providerStatus = normalizeProviderStatus(p.provider_status);
  const status = normalizeStatusCategory(p.status_category ?? null, providerStatus);
  const operatingDayUtc = resolveOperatingDayUtc(kickoffDate, p.operating_day_utc ?? null);

  let timeDisplay = formatStatusBadgeText(status, providerStatus);
  if (status === "SCHED" && kickoffDate) {
    timeDisplay = `${formatTimeUtc(kickoffDate)} UTC`;
  }

  return {
    id: p.id,
    status,
    timeDisplay,
    kickoff: kickoffDate,
    kickoffUtc: kickoffDate ? kickoffDate.toISOString() : null,
    operatingDayUtc,
    providerStatus,
    league,
    isLive: status === "LIVE",
    homeTeam: { name: p.equipo_local, short: getInitials(p.equipo_local) },
    awayTeam: { name: p.equipo_visitante, short: getInitials(p.equipo_visitante) },
    raw: p,
  };
}
