import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getMarketValueSignals } from "../../api/market";
import type { MarketValueSignalItem, MarketValueSignalsResponse } from "../../api/market";
import { humanizeSignalNote } from "../../lib/signalNote";

type FilterState = {
  market_id: number;
  min_edge: number;
  min_ev: number;
  only_complete_baseline: boolean;
  include_incomplete: boolean;
  limit: number;
};

const MARKET_OPTIONS: Array<{ id: number; label: string }> = [
  { id: 1, label: "1X2" },
  { id: 5, label: "Goles Over/Under" },
  { id: 8, label: "Ambos anotan" },
  { id: 10, label: "Doble Chance" },
  { id: 31, label: "Asian Handicap" },
  { id: 45, label: "Corners" },
  { id: 80, label: "Tarjetas" },
];

const BALANCED_PRESET: FilterState = {
  market_id: 5,
  min_edge: 0.02,
  min_ev: 0.01,
  only_complete_baseline: true,
  include_incomplete: false,
  limit: 20,
};

const CONSERVATIVE_PRESET: FilterState = {
  market_id: 5,
  min_edge: 0.04,
  min_ev: 0.03,
  only_complete_baseline: true,
  include_incomplete: false,
  limit: 15,
};

const EXPLORE_PRESET: FilterState = {
  market_id: 5,
  min_edge: -1,
  min_ev: -1,
  only_complete_baseline: false,
  include_incomplete: true,
  limit: 50,
};

const clampLimit = (value: number): number => {
  if (!Number.isFinite(value)) return BALANCED_PRESET.limit;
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
  if (value === 1) return "GANADA";
  if (value === 0) return "PERDIDA";
  return "PENDIENTE";
};

const outcomeClassName = (value: number | null): string => {
  if (value === 1) return "text-primary";
  if (value === 0) return "text-destructive";
  return "text-muted-foreground";
};

export const MarketValueSignalsPage: React.FC = () => {
  const [filters, setFilters] = useState<FilterState>(BALANCED_PRESET);
  const [appliedFilters, setAppliedFilters] = useState<FilterState>(BALANCED_PRESET);
  const [response, setResponse] = useState<MarketValueSignalsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [showAdvanced, setShowAdvanced] = useState<boolean>(false);

  const loadSignals = useCallback(async (params: FilterState) => {
    setLoading(true);
    setError(null);
    try {
      const data = await getMarketValueSignals(params);
      setResponse(data);
    } catch (err) {
      console.error("Error loading market value signals", err);
      setError("No se pudo cargar el radar de oportunidades.");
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
      min_edge: toFinite(filters.min_edge, BALANCED_PRESET.min_edge),
      min_ev: toFinite(filters.min_ev, BALANCED_PRESET.min_ev),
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
      <header className="space-y-2">
        <h1 className="text-2xl font-bold text-foreground">Radar de oportunidades</h1>
        <p className="text-sm text-muted-foreground">
          Esta vista te muestra picks potenciales. Cuando encuentres suficientes, pasa a Simulacion para medir tasa de exito.
        </p>
      </header>

      <section className="bg-muted border border-border rounded-2xl p-4 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-3">
          <div>
            <p className="text-sm text-muted-foreground">
              Snapshot: <span className="text-foreground font-medium">{response?.snapshot_date_used ?? "—"}</span>
              <span className="mx-2">•</span>
              Oportunidades: <span className="text-foreground font-medium">{response?.count ?? 0}</span>
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="px-3 py-2 rounded-lg border border-border bg-secondary text-foreground hover:bg-secondary/80 text-sm"
              onClick={() => applyPreset(CONSERVATIVE_PRESET)}
            >
              Modo conservador
            </button>
            <button
              type="button"
              className="px-3 py-2 rounded-lg border border-ring/30 bg-ring/10 text-foreground hover:bg-ring/20 text-sm"
              onClick={() => applyPreset(BALANCED_PRESET)}
            >
              Modo balanceado
            </button>
            <button
              type="button"
              className="px-3 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm"
              onClick={() => applyPreset(EXPLORE_PRESET)}
            >
              Explorar todo
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Mercado</span>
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
            <span className="text-muted-foreground">Cantidad maxima</span>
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

          <div className="flex items-end gap-2">
            <button
              type="button"
              className="px-4 py-2 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 text-sm"
              onClick={applyFilters}
            >
              Aplicar filtros
            </button>
            <Link
              to="/papertrade"
              className="px-4 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm"
            >
              Ir a Simulacion
            </Link>
          </div>
        </div>

        <div className="flex items-center justify-end">
          <button
            type="button"
            className="text-sm text-primary hover:text-primary/80"
            onClick={() => setShowAdvanced((prev) => !prev)}
          >
            {showAdvanced ? "Ocultar filtros avanzados" : "Mostrar filtros avanzados"}
          </button>
        </div>

        {showAdvanced && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 pt-2 border-t border-border">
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
        )}
      </section>

      {error && (
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      <section className="space-y-3">
        {loading && (
          <div className="bg-muted border border-border rounded-2xl p-8 text-center text-muted-foreground">
            Cargando oportunidades...
          </div>
        )}

        {!loading && !error && items.length === 0 && (
          <div className="bg-muted border border-border rounded-2xl p-8 text-center text-muted-foreground space-y-2">
            <p>No hay oportunidades con los filtros actuales.</p>
            <button
              type="button"
              className="px-3 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm"
              onClick={() => applyPreset(EXPLORE_PRESET)}
            >
              Mostrar mas resultados
            </button>
          </div>
        )}

        {!loading &&
          !error &&
          items.map((item) => (
            <article
              key={`${item.fixture_id}-${item.market_id}-${item.selection}-${item.bookmaker_exec_id}`}
              className="bg-muted border border-border rounded-2xl p-4"
            >
              <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-2">
                <div>
                  <h3 className="text-foreground font-semibold">
                    {(item.home_team ?? "Equipo local") + " vs " + (item.away_team ?? "Equipo visitante")}
                  </h3>
                  <p className="text-xs text-muted-foreground">Inicio: {formatDateTime(item.kickoff_utc)}</p>
                </div>
                <div className={`text-sm font-semibold ${outcomeClassName(item.outcome)}`}>
                  {outcomeLabel(item.outcome)}
                </div>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3 mt-3 text-sm">
                <div className="bg-secondary rounded-lg p-2 border border-border">
                  <div className="text-xs text-muted-foreground">Mercado</div>
                  <div className="text-foreground font-medium">{item.market_name}</div>
                </div>
                <div className="bg-secondary rounded-lg p-2 border border-border">
                  <div className="text-xs text-muted-foreground">Selección</div>
                  <div className="text-foreground font-medium">{item.selection}</div>
                </div>
                <div className="bg-secondary rounded-lg p-2 border border-border">
                  <div className="text-xs text-muted-foreground">Cuota</div>
                  <div className="text-foreground font-medium">{formatOdd(item.odd_exec)}</div>
                </div>
                <div className="bg-secondary rounded-lg p-2 border border-border">
                  <div className="text-xs text-muted-foreground">Ventaja</div>
                  <div className="text-foreground font-medium">{formatPercent(item.edge)}</div>
                </div>
                <div className="bg-secondary rounded-lg p-2 border border-border">
                  <div className="text-xs text-muted-foreground">EV</div>
                  <div className="text-foreground font-medium">{formatPercent(item.ev_market)}</div>
                </div>
                <div className="bg-secondary rounded-lg p-2 border border-border">
                  <div className="text-xs text-muted-foreground">Estado</div>
                  <div className="text-foreground font-medium">{item.status ?? "—"}</div>
                </div>
              </div>

              <p className="text-xs text-muted-foreground mt-3">
                Explicación: <span className="text-foreground">{humanizeSignalNote(item.note)}</span>
              </p>
            </article>
          ))}
      </section>
    </div>
  );
};
