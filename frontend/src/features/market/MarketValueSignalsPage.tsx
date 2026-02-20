import React, { useCallback, useEffect, useState } from "react";
import { getMarketValueSignals } from "../../api/market";
import type { MarketValueSignalItem, MarketValueSignalsResponse } from "../../api/market";

type FilterState = {
  market_id: number;
  min_edge: number;
  min_ev: number;
  only_complete_baseline: boolean;
  include_incomplete: boolean;
  limit: number;
};

const MARKET_OPTIONS: Array<{ id: number; label: string }> = [
  { id: 5, label: "Goals Over/Under" },
  { id: 8, label: "Both Teams Score" },
];

const DEFAULT_FILTERS: FilterState = {
  market_id: 5,
  min_edge: -1,
  min_ev: -1,
  only_complete_baseline: false,
  include_incomplete: false,
  limit: 50,
};

const VALUE_ONLY_PRESET: FilterState = {
  market_id: 5,
  min_edge: 0,
  min_ev: 0,
  only_complete_baseline: true,
  include_incomplete: false,
  limit: 50,
};

const SHOW_ALL_PRESET: FilterState = {
  market_id: 5,
  min_edge: -1,
  min_ev: -1,
  only_complete_baseline: false,
  include_incomplete: true,
  limit: 50,
};

const clampLimit = (value: number): number => {
  if (!Number.isFinite(value)) return DEFAULT_FILTERS.limit;
  return Math.max(1, Math.min(1000, Math.trunc(value)));
};

const toFinite = (value: number, fallback: number): number => {
  if (!Number.isFinite(value)) return fallback;
  return value;
};

const formatDateTime = (value: string | null): string => {
  if (!value) return "—";
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleString();
};

const formatOdd = (value: number | null): string => {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toFixed(2);
};

const formatPercent = (value: number | null): string => {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
};

const outcomeLabel = (value: number | null): string => {
  if (value === 1) return "WIN";
  if (value === 0) return "LOSS";
  return "—";
};

const outcomeClassName = (value: number | null): string => {
  if (value === 1) return "text-primary";
  if (value === 0) return "text-destructive";
  return "text-muted-foreground";
};

export const MarketValueSignalsPage: React.FC = () => {
  const [filters, setFilters] = useState<FilterState>(DEFAULT_FILTERS);
  const [appliedFilters, setAppliedFilters] = useState<FilterState>(DEFAULT_FILTERS);
  const [response, setResponse] = useState<MarketValueSignalsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadSignals = useCallback(async (params: FilterState) => {
    setLoading(true);
    setError(null);
    try {
      const data = await getMarketValueSignals(params);
      setResponse(data);
    } catch (err) {
      console.error("Error loading market value signals", err);
      setError("No se pudo cargar market/value-signals.");
      setResponse(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSignals(appliedFilters);
  }, [appliedFilters, loadSignals]);

  const applyFilters = () => {
    const normalized: FilterState = {
      ...filters,
      min_edge: toFinite(filters.min_edge, DEFAULT_FILTERS.min_edge),
      min_ev: toFinite(filters.min_ev, DEFAULT_FILTERS.min_ev),
      limit: clampLimit(filters.limit),
    };
    setFilters(normalized);
    setAppliedFilters(normalized);
  };

  const applyPreset = (preset: FilterState) => {
    setFilters(preset);
    setAppliedFilters(preset);
  };

  const items: MarketValueSignalItem[] = response?.items ?? [];

  return (
    <div className="px-6 py-6 space-y-6">
      <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-foreground">Market Value Signals</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Snapshot:{" "}
            <span className="text-foreground font-medium">
              {response?.snapshot_date_used ?? "—"}
            </span>{" "}
            <span className="mx-2 text-muted-foreground">•</span>
            Rows: <span className="text-foreground font-medium">{response?.count ?? 0}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className="px-3 py-2 rounded-lg border border-ring/30 bg-ring/10 text-foreground hover:bg-ring/20 text-sm"
            onClick={() => applyPreset(VALUE_ONLY_PRESET)}
          >
            Value only
          </button>
          <button
            type="button"
            className="px-3 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm"
            onClick={() => applyPreset(SHOW_ALL_PRESET)}
          >
            Show all
          </button>
        </div>
      </div>

      <section className="bg-muted border border-border rounded-2xl p-4 space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-6 gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Market</span>
            <select
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={filters.market_id}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, market_id: Number(e.target.value) }));
              }}
            >
              {MARKET_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.id} - {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Min edge</span>
            <input
              type="number"
              step="0.01"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={filters.min_edge}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, min_edge: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Min EV</span>
            <input
              type="number"
              step="0.01"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={filters.min_ev}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, min_ev: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Limit</span>
            <input
              type="number"
              min={1}
              max={1000}
              step={1}
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={filters.limit}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, limit: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex items-center gap-2 text-sm text-muted-foreground mt-6">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-border bg-background"
              checked={filters.only_complete_baseline}
              onChange={(e) => {
                setFilters((prev) => ({
                  ...prev,
                  only_complete_baseline: e.target.checked,
                }));
              }}
            />
            only_complete_baseline
          </label>

          <label className="flex items-center gap-2 text-sm text-muted-foreground mt-6">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-border bg-background"
              checked={filters.include_incomplete}
              onChange={(e) => {
                setFilters((prev) => ({
                  ...prev,
                  include_incomplete: e.target.checked,
                }));
              }}
            />
            include_incomplete
          </label>
        </div>

        <div className="flex items-center justify-end">
          <button
            type="button"
            className="px-4 py-2 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 text-sm"
            onClick={applyFilters}
          >
            Apply filters
          </button>
        </div>
      </section>

      {error && (
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      <section className="bg-muted border border-border rounded-2xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1100px] text-sm">
            <thead>
              <tr className="bg-secondary text-left text-muted-foreground">
                <th className="px-3 py-3">Kickoff</th>
                <th className="px-3 py-3">Match</th>
                <th className="px-3 py-3">Market</th>
                <th className="px-3 py-3 text-right">Odd Exec</th>
                <th className="px-3 py-3 text-right">Fair Odds</th>
                <th className="px-3 py-3 text-right">Edge</th>
                <th className="px-3 py-3 text-right">EV</th>
                <th className="px-3 py-3">Status</th>
                <th className="px-3 py-3">Outcome</th>
                <th className="px-3 py-3">Note</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={10} className="px-3 py-8 text-center text-muted-foreground">
                    Loading value signals...
                  </td>
                </tr>
              )}

              {!loading && !error && items.length === 0 && (
                <tr>
                  <td colSpan={10} className="px-3 py-8 text-center text-muted-foreground">
                    <div className="space-y-2">
                      <p>No rows matched filters.</p>
                      <button
                        type="button"
                        className="px-3 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm"
                        onClick={() => applyPreset(SHOW_ALL_PRESET)}
                      >
                        Show all preset
                      </button>
                    </div>
                  </td>
                </tr>
              )}

              {!loading &&
                !error &&
                items.map((item) => (
                  <tr key={`${item.fixture_id}-${item.market_id}-${item.selection}-${item.bookmaker_exec_id}`} className="border-t border-border">
                    <td className="px-3 py-3 text-muted-foreground">{formatDateTime(item.kickoff_utc)}</td>
                    <td className="px-3 py-3 text-foreground">
                      {(item.home_team ?? "—") + " vs " + (item.away_team ?? "—")}
                    </td>
                    <td className="px-3 py-3 text-foreground">
                      <div className="font-medium">{item.market_name}</div>
                      <div className="text-muted-foreground text-xs">{item.selection}</div>
                    </td>
                    <td className="px-3 py-3 text-right text-foreground">{formatOdd(item.odd_exec)}</td>
                    <td className="px-3 py-3 text-right text-foreground">{formatOdd(item.fair_odds)}</td>
                    <td className="px-3 py-3 text-right text-foreground">{formatPercent(item.edge)}</td>
                    <td className="px-3 py-3 text-right text-foreground">{formatPercent(item.ev_market)}</td>
                    <td className="px-3 py-3 text-muted-foreground">{item.status ?? "—"}</td>
                    <td className={`px-3 py-3 font-medium ${outcomeClassName(item.outcome)}`}>
                      {outcomeLabel(item.outcome)}
                    </td>
                    <td className="px-3 py-3 text-xs text-accent-amber">{item.note ?? "—"}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};
