import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Crosshair } from "lucide-react";
import { papertradeListBets, papertradeSummary } from "../../api/papertrade";
import type { PapertradeBetRow, PapertradeSummaryResponse } from "../../api/papertrade";
import { PickCard } from "./components/PickCard";

const LEAGUE_FILTERS: { id: number | null; label: string }[] = [
  { id: null, label: "Todas" },
  { id: 78, label: "Bundesliga" },
  { id: 39, label: "EPL" },
  { id: 140, label: "La Liga" },
  { id: 135, label: "Serie A" },
  { id: 88, label: "Eredivisie" },
];

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

export const PicksPage: React.FC = () => {
  const [snapshotDate, setSnapshotDate] = useState(todayISO);
  const [leagueFilter, setLeagueFilter] = useState<number | null>(null);
  const [bets, setBets] = useState<PapertradeBetRow[]>([]);
  const [summary, setSummary] = useState<PapertradeSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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
    } catch {
      setError("No se pudieron cargar los picks. Verificá que el pipeline haya corrido.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchData(snapshotDate);
  }, [snapshotDate, fetchData]);

  const filtered = useMemo(() => {
    if (leagueFilter == null) return bets;
    return bets.filter((b) => b.league_id === leagueFilter);
  }, [bets, leagueFilter]);

  const avgEdge = useMemo(() => {
    const edges = filtered.filter((b) => b.edge != null).map((b) => b.edge!);
    if (edges.length === 0) return null;
    return edges.reduce((a, b) => a + b, 0) / edges.length;
  }, [filtered]);

  const totalKelly = useMemo(() => {
    return filtered.filter((b) => b.stake != null).reduce((acc, b) => acc + b.stake!, 0);
  }, [filtered]);

  return (
    <div className="min-h-full bg-background text-foreground">
      {/* Header */}
      <header className="h-16 border-b border-border bg-background flex items-center justify-between px-8 flex-shrink-0">
        <div className="flex items-center gap-2">
          <Crosshair size={20} className="text-primary" />
          <span className="text-sm font-bold text-foreground">Picks del Día</span>
        </div>
        <input
          type="date"
          value={snapshotDate}
          onChange={(e) => setSnapshotDate(e.target.value)}
          className="bg-secondary border border-border text-foreground text-sm rounded-lg px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-ring"
        />
      </header>

      <div className="flex-1 overflow-y-auto p-6 lg:p-8">
        <div className="max-w-5xl mx-auto space-y-6">
          {/* League filter chips */}
          <div className="flex flex-wrap gap-2">
            {LEAGUE_FILTERS.map((lf) => (
              <button
                key={lf.id ?? "all"}
                type="button"
                onClick={() => setLeagueFilter(lf.id)}
                className={`px-3 py-1.5 rounded-full text-xs font-bold border transition-all duration-150 active:scale-95 ${
                  leagueFilter === lf.id
                    ? "bg-primary/15 border-primary text-primary"
                    : "bg-secondary border-border text-muted-foreground hover:text-foreground hover:border-primary/40"
                }`}
              >
                {lf.label}
              </button>
            ))}
          </div>

          {/* Error */}
          {error && (
            <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-4 text-sm text-destructive">
              {error}
            </div>
          )}

          {/* Loading skeleton */}
          {loading && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {[1, 2, 3].map((i) => (
                <div key={i} className="bg-card rounded-xl border border-border p-5 space-y-4">
                  <div className="flex justify-between">
                    <div className="space-y-2 flex-1">
                      <div className="skeleton h-5 w-3/4" />
                      <div className="skeleton h-3 w-1/3" />
                    </div>
                    <div className="skeleton h-6 w-14 rounded-full" />
                  </div>
                  <div className="skeleton h-7 w-40 rounded-lg" />
                  <div className="grid grid-cols-4 gap-3">
                    <div className="skeleton h-16 rounded-lg" />
                    <div className="skeleton h-16 rounded-lg" />
                    <div className="skeleton h-16 rounded-lg" />
                    <div className="skeleton h-16 rounded-lg" />
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Empty state */}
          {!loading && !error && filtered.length === 0 && (
            <div className="bg-muted border border-border rounded-2xl p-8 text-center space-y-2 animate-fade-up">
              <Crosshair size={32} className="mx-auto text-muted-foreground" />
              <p className="text-foreground font-bold">No hay picks para esta fecha</p>
              <p className="text-sm text-muted-foreground">
                Verificá que el pipeline haya corrido para el {snapshotDate} o seleccioná otra fecha.
              </p>
            </div>
          )}

          {/* Picks grid */}
          {!loading && filtered.length > 0 && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 stagger-children">
              {filtered.map((bet) => (
                <PickCard key={bet.id} bet={bet} />
              ))}
            </div>
          )}

          {/* Summary bar */}
          {!loading && filtered.length > 0 && (
            <div className="bg-card rounded-xl border border-border shadow-xl p-4 flex flex-wrap items-center justify-between gap-4 animate-fade-up">
              <div className="flex items-center gap-6">
                <div>
                  <p className="text-[11px] text-muted-foreground uppercase font-semibold">Total Picks</p>
                  <p className="text-lg font-bold text-foreground">{filtered.length}</p>
                </div>
                {avgEdge != null && (
                  <div>
                    <p className="text-[11px] text-muted-foreground uppercase font-semibold">Edge Promedio</p>
                    <p className="text-lg font-bold text-primary">+{(avgEdge * 100).toFixed(1)}%</p>
                  </div>
                )}
                <div>
                  <p className="text-[11px] text-muted-foreground uppercase font-semibold">Kelly Total</p>
                  <p className="text-lg font-bold text-foreground">{(totalKelly * 100).toFixed(1)}%</p>
                </div>
              </div>
              {summary && (
                <div className="text-xs text-muted-foreground">
                  Bets totales: {summary.total_bets} | Win rate: {summary.win_rate != null ? `${(summary.win_rate * 100).toFixed(0)}%` : "—"}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
