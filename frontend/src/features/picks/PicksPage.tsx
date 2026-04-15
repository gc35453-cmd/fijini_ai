import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CalendarDays, ChevronDown, Crosshair, TrendingUp } from "lucide-react";
import { papertradeListBets, papertradeSummary } from "../../api/papertrade";
import type { PapertradeBetRow, PapertradeSummaryResponse } from "../../api/papertrade";
import { PicksMatchList } from "./components/PicksMatchList";
import { PickDetail } from "./components/PickDetail";
import { PendingExecutionPanel } from "./components/PendingExecutionPanel";

const LEAGUE_FILTERS: { id: number | null; label: string; logo: string | null }[] = [
  { id: null, label: "Todas las ligas", logo: null },
  { id: 78, label: "Bundesliga", logo: "https://media.api-sports.io/football/leagues/78.png" },
  { id: 39, label: "Premier League", logo: "https://media.api-sports.io/football/leagues/39.png" },
  { id: 140, label: "La Liga", logo: "https://media.api-sports.io/football/leagues/140.png" },
  { id: 135, label: "Serie A", logo: "https://media.api-sports.io/football/leagues/135.png" },
  { id: 88, label: "Eredivisie", logo: "https://media.api-sports.io/football/leagues/88.png" },
  { id: 61, label: "Ligue 1", logo: "https://media.api-sports.io/football/leagues/61.png" },
  { id: 71, label: "Brasileirão", logo: "https://media.api-sports.io/football/leagues/71.png" },
  { id: 203, label: "Süper Lig", logo: "https://media.api-sports.io/football/leagues/203.png" },
  { id: 94, label: "Primeira Liga", logo: "https://media.api-sports.io/football/leagues/94.png" },
];

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

// ---------------------------------------------------------------------------
// League dropdown
// ---------------------------------------------------------------------------
const LeagueDropdown: React.FC<{
  value: number | null;
  onChange: (id: number | null) => void;
}> = ({ value, onChange }) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const selected = LEAGUE_FILTERS.find((lf) => lf.id === value) ?? LEAGUE_FILTERS[0];

  // Close on outside click
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  // Close on Escape
  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex items-center gap-2.5 rounded-xl border border-border/30 bg-white/[0.02] px-3.5 py-2 transition hover:border-primary/20 hover:bg-white/[0.04]"
      >
        {selected.logo ? (
          <img src={selected.logo} alt="" className="h-5 w-5 object-contain" />
        ) : (
          <Crosshair className="h-4 w-4 text-primary/60" />
        )}
        <span className="text-xs font-medium text-foreground/80">{selected.label}</span>
        <ChevronDown
          className={`h-3.5 w-3.5 text-muted-foreground/40 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
        />
      </button>

      {/* Dropdown menu */}
      <div
        className={`absolute left-0 top-full z-50 mt-1.5 min-w-[220px] max-h-[400px] overflow-y-auto overflow-x-hidden rounded-xl border border-border/30 bg-card shadow-xl transition-all duration-200 origin-top ${
          open
            ? "scale-y-100 opacity-100"
            : "pointer-events-none scale-y-95 opacity-0"
        }`}
      >
        {LEAGUE_FILTERS.map((lf) => {
          const isActive = lf.id === value;
          return (
            <button
              key={lf.id ?? "all"}
              type="button"
              onClick={() => {
                onChange(lf.id);
                setOpen(false);
              }}
              className={`flex w-full items-center gap-3 px-3.5 py-2.5 text-left text-xs transition ${
                isActive
                  ? "bg-primary/10 text-primary"
                  : "text-foreground/70 hover:bg-white/[0.04] hover:text-foreground"
              }`}
            >
              {lf.logo ? (
                <img src={lf.logo} alt="" className="h-5 w-5 object-contain" />
              ) : (
                <Crosshair className="h-4 w-4 text-muted-foreground/40" />
              )}
              <span className="font-medium">{lf.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
};

export const PicksPage: React.FC = () => {
  const [snapshotDate, setSnapshotDate] = useState(todayISO);
  const [leagueFilter, setLeagueFilter] = useState<number | null>(null);
  const [bets, setBets] = useState<PapertradeBetRow[]>([]);
  const [summary, setSummary] = useState<PapertradeSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedBet, setSelectedBet] = useState<PapertradeBetRow | null>(null);

  const fetchData = useCallback(async (date: string) => {
    setLoading(true);
    setError(null);
    try {
      const [betsRes, summaryRes] = await Promise.all([
        papertradeListBets({ snapshot_date: date, limit: 500 }),
        papertradeSummary(date),
      ]);
      setBets(betsRes.items);
      setSummary(summaryRes);
      // Auto-select first bet
      setSelectedBet(betsRes.items[0] ?? null);
    } catch {
      setError("No pudimos cargar la selección del día. Inténtalo de nuevo.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchData(snapshotDate);
  }, [snapshotDate, fetchData]);

  // Filter by league
  const displayed = useMemo(() => {
    if (leagueFilter == null) return bets;
    return bets.filter((b) => b.league_id === leagueFilter);
  }, [bets, leagueFilter]);

  // Keep selection in sync with filtered list
  useEffect(() => {
    if (displayed.length > 0 && selectedBet && !displayed.find((b) => b.id === selectedBet.id)) {
      setSelectedBet(displayed[0]);
    }
  }, [displayed, selectedBet]);

  const avgEdge = useMemo(() => {
    const edges = displayed.filter((b) => b.edge != null).map((b) => b.edge!);
    if (edges.length === 0) return null;
    return edges.reduce((a, b) => a + b, 0) / edges.length;
  }, [displayed]);

  const panelOpen = selectedBet !== null;

  // Keep last bet visible during close animation
  const lastBetRef = useRef<PapertradeBetRow | null>(null);
  if (selectedBet) lastBetRef.current = selectedBet;
  const displayedBet = selectedBet ?? lastBetRef.current;

  return (
    <div className="page-enter flex h-full">
      <div className={`flex-1 overflow-y-auto transition-all ${panelOpen ? "lg:mr-[420px]" : ""}`}>
        <div className="space-y-5 px-6 py-6 lg:px-8">
          <section className="panel-strong relative z-10 rounded-[30px] p-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <div className="eyebrow">Picks</div>
                <h1 className="mt-2 text-3xl font-semibold tracking-[-0.04em] text-white">
                  Selección prioritaria del día.
                </h1>
                <p className="mt-3 max-w-2xl text-sm leading-7 text-white/46">
                  Mercado, probabilidad calibrada y ejecución sugerida en una sola vista.
                </p>
              </div>

              <label className="panel-base flex cursor-pointer items-center gap-2.5 rounded-2xl px-3.5 py-2.5 transition focus-within:border-primary/30">
                <CalendarDays className="h-4 w-4 text-primary/60" />
                <div>
                  <div className="text-[9px] uppercase tracking-wider text-muted-foreground/40">
                    Fecha
                  </div>
                  <input
                    type="date"
                    value={snapshotDate}
                    onChange={(e) => setSnapshotDate(e.target.value)}
                    className="mt-0.5 bg-transparent text-xs font-medium text-foreground/80 outline-none"
                  />
                </div>
              </label>
            </div>

            <div className="mt-5 flex flex-wrap items-center gap-3">
              <LeagueDropdown value={leagueFilter} onChange={setLeagueFilter} />

              <div className="hidden h-4 w-px bg-border/30 sm:block" />

              {summary && (
                <div className="flex flex-wrap items-center gap-4 text-[10px] text-muted-foreground/55">
                  <span>
                    <span className="font-mono text-foreground/75">{displayed.length}</span> señales
                  </span>
                  {avgEdge != null && (
                    <span className="flex items-center gap-1">
                      <TrendingUp className="h-3 w-3 text-emerald-400/60" />
                      <span className="font-mono text-emerald-400/80">
                        +{(avgEdge * 100).toFixed(1)}%
                      </span>
                      ventaja media
                    </span>
                  )}
                  <span>
                    <span className="font-mono text-emerald-400/60">{summary.wins}</span> gan.{" "}
                    <span className="font-mono text-red-400/60">{summary.losses}</span> per.{" "}
                    <span className="font-mono text-amber-400/60">{summary.pending}</span> pend.
                  </span>
                </div>
              )}
            </div>
          </section>

          {error && (
            <div className="rounded-xl border border-red-400/15 bg-red-400/5 px-4 py-3 text-xs text-red-400">
              {error}
            </div>
          )}

          {loading && (
            <div className="space-y-4">
              {[1, 2].map((g) => (
                <div key={g} className="overflow-hidden rounded-2xl border border-border/40">
                  <div className="flex items-center gap-3 bg-card px-4 py-3">
                    <div className="h-5 w-10 rounded-lg bg-muted/50 skeleton" />
                    <div className="h-4 w-24 rounded bg-muted/50 skeleton" />
                  </div>
                  <div className="divide-y divide-border/20">
                    {[1, 2, 3].map((r) => (
                      <div key={r} className="grid grid-cols-[60px_1fr_auto_auto] items-center gap-x-3 px-4 py-3">
                        <div className="h-4 w-10 rounded bg-muted/50 skeleton" />
                        <div className="space-y-1.5">
                          <div className="h-3.5 w-32 rounded bg-muted/50 skeleton" />
                          <div className="h-3.5 w-28 rounded bg-muted/50 skeleton" />
                        </div>
                        <div className="h-4 w-12 rounded bg-muted/50 skeleton" />
                        <div className="h-5 w-12 rounded bg-muted/50 skeleton" />
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}

          {!loading && !error && displayed.length === 0 && (
            <div className="py-16 text-center">
              <Crosshair className="mx-auto mb-3 h-7 w-7 text-muted-foreground/15" />
              <p className="text-sm font-medium text-muted-foreground/60">
                No hay picks para esta fecha
              </p>
              <p className="mx-auto mt-1.5 max-w-xs text-xs text-muted-foreground/30">
                Avenor publica señales cuando la cobertura de cuotas y la lectura del modelo
                alcanzan el umbral mínimo de confianza.
              </p>
            </div>
          )}

          <PendingExecutionPanel />

          {!loading && displayed.length > 0 && (
            <PicksMatchList
              bets={displayed}
              selectedId={selectedBet?.id ?? null}
              onSelect={setSelectedBet}
            />
          )}
        </div>
      </div>

      <div
        className={`fixed inset-0 z-30 bg-black/50 transition-opacity duration-300 lg:hidden ${
          panelOpen ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={() => setSelectedBet(null)}
      />
      <aside
        className={`fixed right-0 top-0 z-40 h-full w-[420px] max-w-[90vw] border-l border-border/20 bg-background/95 pb-20 backdrop-blur-xl transition-transform duration-300 ease-out lg:top-auto lg:z-10 lg:pb-0 ${
          panelOpen ? "translate-x-0" : "translate-x-full"
        }`}
      >
        {displayedBet && (
          <PickDetail bet={displayedBet} onClose={() => setSelectedBet(null)} />
        )}
      </aside>
    </div>
  );
};
