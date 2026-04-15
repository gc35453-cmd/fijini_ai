import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import type { PapertradeBetRow } from "../../../api/papertrade";

// ---------------------------------------------------------------------------
// Mappings
// ---------------------------------------------------------------------------

const LEAGUE_INFO: Record<number, { code: string; name: string; logo: string }> = {
  78: { code: "BUN", name: "Bundesliga", logo: "https://media.api-sports.io/football/leagues/78.png" },
  39: { code: "EPL", name: "Premier League", logo: "https://media.api-sports.io/football/leagues/39.png" },
  140: { code: "LAL", name: "La Liga", logo: "https://media.api-sports.io/football/leagues/140.png" },
  135: { code: "SER", name: "Serie A", logo: "https://media.api-sports.io/football/leagues/135.png" },
  88: { code: "ERE", name: "Eredivisie", logo: "https://media.api-sports.io/football/leagues/88.png" },
  61: { code: "L1", name: "Ligue 1", logo: "https://media.api-sports.io/football/leagues/61.png" },
  71: { code: "BRA", name: "Brasileirão", logo: "https://media.api-sports.io/football/leagues/71.png" },
  203: { code: "SUP", name: "Süper Lig", logo: "https://media.api-sports.io/football/leagues/203.png" },
  94: { code: "PRI", name: "Primeira Liga", logo: "https://media.api-sports.io/football/leagues/94.png" },
};

const MARKET_SHORT: Record<number, string> = {
  1: "1X2",
  5: "TOT",
  8: "BTTS",
  10: "DC",
  31: "AH",
  45: "CRN",
  80: "CRD",
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatKickoff(iso: string | null): { time: string; status: string } {
  if (!iso) return { time: "--:--", status: "" };
  const d = new Date(iso);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return { time: `${hh}:${mm}`, status: "" };
}

function resultBadge(result: number | null) {
  if (result == null)
    return { label: "PEND.", cls: "bg-amber-400/10 text-amber-400" };
  if (result > 0)
    return { label: "GAN.", cls: "bg-emerald-400/10 text-emerald-400" };
  return { label: "PER.", cls: "bg-red-400/10 text-red-400" };
}

function settledLabel(result: number | null, settledAt: string | null): string {
  if (result == null) return "";
  if (settledAt) return "Cierre";
  return result > 0 ? "Cierre" : "Cierre";
}

function marketLabel(marketId: number, selection: string): string {
  const short = MARKET_SHORT[marketId] ?? `M${marketId}`;
  return `${short} ${selection}`;
}

// ---------------------------------------------------------------------------
// Group bets by league
// ---------------------------------------------------------------------------

type LeagueGroup = {
  leagueId: number | null;
  code: string;
  name: string;
  logo: string | null;
  bets: PapertradeBetRow[];
};

function groupByLeague(bets: PapertradeBetRow[]): LeagueGroup[] {
  const map = new Map<number | null, PapertradeBetRow[]>();

  for (const bet of bets) {
    const key = bet.league_id ?? null;
    const arr = map.get(key);
    if (arr) arr.push(bet);
    else map.set(key, [bet]);
  }

  const groups: LeagueGroup[] = [];
  for (const [leagueId, leagueBets] of map) {
    const info = leagueId != null ? LEAGUE_INFO[leagueId] : null;
    leagueBets.sort((a, b) =>
      (a.kickoff_utc ?? "").localeCompare(b.kickoff_utc ?? ""),
    );
    groups.push({
      leagueId,
      code: info?.code ?? "---",
      name: info?.name ?? "Otra liga",
      logo: info?.logo ?? null,
      bets: leagueBets,
    });
  }

  // Known leagues first (by code), unknown last
  groups.sort((a, b) => {
    if (a.leagueId == null) return 1;
    if (b.leagueId == null) return -1;
    return a.code.localeCompare(b.code);
  });

  return groups;
}

// ---------------------------------------------------------------------------
// Collapsible league section
// ---------------------------------------------------------------------------

interface LeagueSectionProps {
  group: LeagueGroup;
  selectedId: number | null;
  onSelect: (bet: PapertradeBetRow) => void;
  defaultOpen?: boolean;
}

const LeagueSection: React.FC<LeagueSectionProps> = ({
  group,
  selectedId,
  onSelect,
  defaultOpen = true,
}) => {
  const [open, setOpen] = useState(defaultOpen);
  const contentRef = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | "auto">("auto");

  // Measure content height for smooth animation
  const measureHeight = useCallback(() => {
    if (contentRef.current) {
      setHeight(contentRef.current.scrollHeight);
    }
  }, []);

  // Remeasure when bets change
  useEffect(() => {
    measureHeight();
  }, [group.bets.length, measureHeight]);

  // Initial measurement
  useEffect(() => {
    measureHeight();
  }, [measureHeight]);

  const toggle = () => setOpen((prev) => !prev);

  return (
    <div className="overflow-hidden rounded-2xl border border-border/40">
      <button
        type="button"
        onClick={toggle}
        className="flex w-full items-center justify-between bg-card/75 px-4 py-3 transition-colors hover:bg-card/90"
      >
        <div className="flex items-center gap-4 pl-2">
          {group.logo ? (
            <img src={group.logo} alt="" className="h-7 w-7 object-contain" loading="lazy" />
          ) : (
            <span className="flex h-7 w-7 items-center justify-center rounded bg-primary/15 text-[9px] font-bold text-primary">
              {group.code.slice(0, 2)}
            </span>
          )}
          <span className="text-sm font-medium text-foreground/80">
            {group.name}
          </span>
        </div>
        <div className="flex items-center gap-2.5">
          <span className="text-xs tabular-nums text-muted-foreground/50">
            {group.bets.length}
          </span>
          <ChevronDown
            className={`h-4 w-4 text-muted-foreground/40 transition-transform duration-300 ease-out ${
              open ? "rotate-0" : "-rotate-90"
            }`}
          />
        </div>
      </button>

      <div
        style={{
          maxHeight: open ? (height === "auto" ? "9999px" : `${height}px`) : "0px",
          opacity: open ? 1 : 0,
        }}
        className="transition-[max-height,opacity] duration-300 ease-out overflow-hidden"
      >
        <div ref={contentRef} className="divide-y divide-border/20">
          {group.bets.map((bet) => {
            const isSelected = bet.id === selectedId;
            const { time } = formatKickoff(bet.kickoff_utc);
            const settled = settledLabel(bet.result, bet.settled_at_utc);
            const badge = resultBadge(bet.result);
            const edgePct =
              bet.edge != null ? `+${(bet.edge * 100).toFixed(1)}%` : null;
            const home = bet.home_team ?? "Equipo A";
            const away = bet.away_team ?? "Equipo B";
            const mkt = marketLabel(bet.market_id, bet.selection);
            const homeLogo = bet.home_team_logo;
            const awayLogo = bet.away_team_logo;

            return (
              <div
                key={bet.id}
                role="button"
                tabIndex={0}
                onClick={() => onSelect(bet)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") onSelect(bet);
                }}
                className={`grid cursor-pointer grid-cols-[60px_auto_1fr_auto_auto] items-center gap-x-3 px-4 py-3 transition-colors duration-150 ${
                  isSelected
                    ? "border-l-2 border-l-primary bg-primary/[0.06]"
                    : "border-l-2 border-l-transparent hover:bg-white/[0.03]"
                }`}
              >
                <div className="text-center">
                  <div className="text-xs font-medium text-muted-foreground">
                    {time}
                  </div>
                  {settled && (
                    <div className="mt-0.5 text-[10px] text-muted-foreground/50">
                      {settled}
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-3">
                  <div className="h-10 w-px bg-border/40" />
                  <div className="flex flex-col items-center gap-1">
                    {homeLogo ? (
                      <img src={homeLogo} alt="" className="h-5 w-5 object-contain" loading="lazy" />
                    ) : (
                      <div className="h-5 w-5 rounded-full bg-muted/40" />
                    )}
                    {awayLogo ? (
                      <img src={awayLogo} alt="" className="h-5 w-5 object-contain" loading="lazy" />
                    ) : (
                      <div className="h-5 w-5 rounded-full bg-muted/40" />
                    )}
                  </div>
                </div>

                <div className="min-w-0">
                  <div className="truncate text-sm font-medium text-foreground/90">
                    {home}
                  </div>
                  <div className="truncate text-sm text-foreground/60">
                    {away}
                  </div>
                </div>

                <div className="text-right">
                  {edgePct && (
                    <div className="font-mono text-sm font-semibold text-emerald-400">
                      {edgePct}
                    </div>
                  )}
                  <div className="text-[10px] text-muted-foreground/50">
                    {mkt}
                  </div>
                </div>

                <div className="w-14 text-right">
                  <span
                    className={`inline-block rounded px-2 py-0.5 text-[10px] font-bold ${badge.cls}`}
                  >
                    {badge.label}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

interface PicksMatchListProps {
  bets: PapertradeBetRow[];
  selectedId: number | null;
  onSelect: (bet: PapertradeBetRow) => void;
}

export const PicksMatchList: React.FC<PicksMatchListProps> = ({
  bets,
  selectedId,
  onSelect,
}) => {
  const groups = useMemo(() => groupByLeague(bets), [bets]);

  return (
    <div className="space-y-4">
      {groups.map((group) => (
        <LeagueSection
          key={group.code}
          group={group}
          selectedId={selectedId}
          onSelect={onSelect}
        />
      ))}
    </div>
  );
};
