import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Search, SlidersHorizontal } from "lucide-react";
import { apuestasApi } from "../../api/apuestas";
import { partidosApi } from "../../api/partidos";
import {
  BANKROLL_KEY,
  FAVORITES_KEY,
  LEGACY_BANKROLL_KEYS,
  LEGACY_FAVORITES_KEYS,
} from "../../lib/storageKeys";
import { useAuth } from "../../hooks/useAuth";
import { useLocalStorageState } from "../../hooks/useLocalStorage";
import { useSettings } from "../../hooks/useSettings";
import type { ApuestasRecomendadasCategorizadas } from "../../types";
import { DetailPanel } from "./components/DetailPanel";
import { OpportunityItem } from "./components/OpportunityItem";
import { StatCard, type StatVM } from "./components/StatCard";
import {
  buildOpportunityVM,
  type BetType,
  type OpportunityVM,
  formatTodayShort,
} from "./viewModels";

type SortKey = "ev_desc" | "prob_desc" | "odds_asc";

// Tipado explícito para evitar TS7006 en el map
type SonadoraItem = ApuestasRecomendadasCategorizadas["sonadoras"][number];

function sumCounts(x: ApuestasRecomendadasCategorizadas | null) {
  if (!x) return 0;
  return (x.pro?.length ?? 0) + (x.valor?.length ?? 0) + (x.sonadoras?.length ?? 0);
}

function mapCategoriaParamToType(value: string | null): BetType | null {
  const normalized = String(value ?? "").trim().toLowerCase();
  if (normalized === "pro") return "PRO";
  if (normalized === "valor" || normalized === "value") return "VALUE";
  if (normalized === "sonadoras" || normalized === "sonadora" || normalized === "dreamer") {
    return "DREAMER";
  }
  return null;
}

export const ApuestasRecomendarPage: React.FC = () => {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [settings] = useSettings();

  const [payload, setPayload] = useState<ApuestasRecomendadasCategorizadas | null>(null);

  const [cantidad, setCantidad] = useState<number>(20);
  const [minProb, setMinProb] = useState<number>(0.4);

  const [search, setSearch] = useState<string>("");
  const [typeFilter, setTypeFilter] = useState<BetType | "ALL">("ALL");
  const [sortKey, setSortKey] = useState<SortKey>("ev_desc");

  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [bankroll, setBankroll] = useState<number>(() => {
    const raw =
      localStorage.getItem(BANKROLL_KEY) ??
      LEGACY_BANKROLL_KEYS.map((key) => localStorage.getItem(key)).find((value) => value != null) ??
      null;
    const n = raw ? Number(raw) : 0;
    return Number.isFinite(n) ? n : 0;
  });

  useEffect(() => {
    localStorage.setItem(BANKROLL_KEY, String(bankroll ?? 0));
    for (const legacyKey of LEGACY_BANKROLL_KEYS) {
      localStorage.removeItem(legacyKey);
    }
  }, [bankroll]);

  const [favorites, setFavorites] = useLocalStorageState<string[]>(FAVORITES_KEY, [], {
    legacyKeys: LEGACY_FAVORITES_KEYS,
  });

  const partidoIdQuery = searchParams.get("partidoId");
  const partidoIdFilter = partidoIdQuery != null && partidoIdQuery !== "" ? Number(partidoIdQuery) : null;
  const validPartidoIdFilter = Number.isFinite(partidoIdFilter) ? partidoIdFilter : null;
  const homeFilter = (searchParams.get("home") ?? "").trim();
  const awayFilter = (searchParams.get("away") ?? "").trim();
  const homeFilterNorm = homeFilter.toLowerCase();
  const awayFilterNorm = awayFilter.toLowerCase();
  const categoryFromQuery = mapCategoriaParamToType(searchParams.get("categoria"));

  const hasPartidoContext = validPartidoIdFilter != null || homeFilterNorm.length > 0 || awayFilterNorm.length > 0;
  const partidoContextLabel = [homeFilter, awayFilter].filter(Boolean).join(" vs ");

  useEffect(() => {
    if (!categoryFromQuery) return;
    setTypeFilter(categoryFromQuery);
  }, [categoryFromQuery]);

  useEffect(() => {
    if (!hasPartidoContext) return;
    if (search.trim().length > 0) return;
    if (partidoContextLabel) {
      setSearch(partidoContextLabel);
    }
  }, [hasPartidoContext, partidoContextLabel, search]);

  const isFavorite = (id: string) => favorites.includes(id);

  const toggleFavorite = (opportunity: OpportunityVM) => {
    const id = String(opportunity.id);
    setFavorites((prev) =>
      prev.includes(id) ? prev.filter((fav) => fav !== id) : [...prev, id],
    );
  };

  const fetchRecs = async () => {
    try {
      setLoading(true);
      setError(null);

      const data =
        validPartidoIdFilter != null
          ? await partidosApi.getRecomendaciones(validPartidoIdFilter, {
              cantidad,
              min_probabilidad: minProb,
              auto_preparar: true,
            })
          : await apuestasApi.getRecomendadasCategorizadas({
              cantidad,
              min_probabilidad: minProb,
            });

      setPayload(data);

      const total = sumCounts(data);
      if (total > 0) {
        // Keep selection stable when possible.
        const allIds = new Set([
          ...(data.pro ?? []).map((x) => String(x.id)),
          ...(data.valor ?? []).map((x) => String(x.id)),
          ...(data.sonadoras ?? []).map((x: SonadoraItem) => String(x.id)),
        ]);

        if (!selectedId || !allIds.has(selectedId)) {
          const first = data.pro?.[0] ?? data.valor?.[0] ?? data.sonadoras?.[0] ?? null;
          setSelectedId(first ? String(first.id) : null);
        }
      } else {
        setSelectedId(null);
      }
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? "Error al obtener recomendaciones");
      setPayload(null);
      setSelectedId(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchRecs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [validPartidoIdFilter]);

  const opportunities: OpportunityVM[] = useMemo(() => {
    if (!payload) return [];

    const out: OpportunityVM[] = [];
    for (const r of payload.pro ?? []) out.push(buildOpportunityVM(r, "PRO", bankroll));
    for (const r of payload.valor ?? []) out.push(buildOpportunityVM(r, "VALUE", bankroll));
    for (const r of payload.sonadoras ?? [])
      out.push(buildOpportunityVM(r, "DREAMER", bankroll));

    return out;
  }, [payload, bankroll]);

  const filtered: OpportunityVM[] = useMemo(() => {
    const q = search.trim().toLowerCase();
    const normalizedQuery = q.replace(/\bvs\.?\b/g, " ").replace(/\s+/g, " ").trim();
    const queryTokens = normalizedQuery.length > 0 ? normalizedQuery.split(" ").filter(Boolean) : [];
    let list = opportunities;

    if (validPartidoIdFilter != null) {
      const byId = list.filter((x) => Number(x.raw.partido_id) === validPartidoIdFilter);
      if (byId.length > 0) {
        list = byId;
      }
    }

    if (homeFilterNorm || awayFilterNorm) {
      list = list.filter((x) => {
        const home = x.homeTeam.name.toLowerCase();
        const away = x.awayTeam.name.toLowerCase();
        const homeMatches = !homeFilterNorm || home.includes(homeFilterNorm);
        const awayMatches = !awayFilterNorm || away.includes(awayFilterNorm);
        return homeMatches && awayMatches;
      });
    }

    if (typeFilter !== "ALL") {
      list = list.filter((x) => x.type === typeFilter);
    }

    if (queryTokens.length > 0) {
      list = list.filter((x) => {
        const hay = [x.homeTeam.name, x.awayTeam.name, x.league, x.pick, x.raw.mercado]
          .join(" ")
          .toLowerCase();
        return queryTokens.every((token) => hay.includes(token));
      });
    }

    const sorted = [...list];
    sorted.sort((a, b) => {
      switch (sortKey) {
        case "prob_desc":
          return b.aiProb - a.aiProb;
        case "odds_asc":
          return a.odds - b.odds;
        case "ev_desc":
        default:
          return b.ev - a.ev;
      }
    });

    return sorted;
  }, [awayFilterNorm, homeFilterNorm, opportunities, search, sortKey, typeFilter, validPartidoIdFilter]);

  const selected = useMemo(() => {
    if (!selectedId) return null;
    return filtered.find((x) => x.id === selectedId) ?? null;
  }, [filtered, selectedId]);

  useEffect(() => {
    if (filtered.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }
    if (selectedId != null && filtered.some((x) => x.id === selectedId)) return;
    setSelectedId(filtered[0].id);
  }, [filtered, selectedId]);

  const handleRegisterBet = async (opportunity: OpportunityVM) => {
    const usuarioId = user?.id;
    if (!usuarioId) {
      alert("No se pudo identificar el usuario. Iniciá sesión nuevamente.");
      return;
    }

    const partidoId = Number(opportunity.raw.partido_id);
    if (!Number.isFinite(partidoId)) {
      alert("No se pudo determinar el partido real para registrar la apuesta.");
      return;
    }

    const tipo =
      opportunity.raw.mercado ||
      opportunity.raw.pick ||
      "manual";

    let monto = Number(opportunity.stakeAmount);
    if (!Number.isFinite(monto) || monto <= 0) {
      const rawMonto = window.prompt("Monto de la apuesta (número)");
      if (rawMonto === null) return;
      monto = Number(rawMonto);
    }

    if (!Number.isFinite(monto) || monto <= 0) {
      alert("Monto inválido. Ingresá un número mayor a 0.");
      return;
    }

    try {
      if (settings.confirmBeforeRegisterBet) {
        const message =
          `Confirmar registro de apuesta?\n\n` +
          `Partido: ${opportunity.homeTeam.name} vs ${opportunity.awayTeam.name}\n` +
          `Pick: ${opportunity.pick}\n` +
          `Odds: ${opportunity.odds.toFixed(2)}\n` +
          `Monto: ${monto}`;
        const confirmed = window.confirm(message);
        if (!confirmed) return;
      }
      await apuestasApi.create({
        partido_id: partidoId,
        tipo,
        monto,
      });
      alert("Apuesta registrada.");
    } catch (e) {
      console.error(e);
      alert("No se pudo registrar la apuesta.");
    }
  };

  const total = opportunities.length;
  const proCount = opportunities.filter((o) => o.type === "PRO").length;
  const valueCount = opportunities.filter((o) => o.type === "VALUE").length;
  const dreamerCount = opportunities.filter((o) => o.type === "DREAMER").length;

  const stats: StatVM[] = useMemo(
    () => [
      {
        label: "Total oportunidades",
        value: total.toString(),
        trend: undefined,
        trendLabel: loading ? "cargando" : formatTodayShort(),
        iconName: "dataset",
        colorClass: "text-primary",
      },
      {
        label: "Picks PRO",
        value: proCount.toString(),
        trendLabel: proCount > 0 ? "núcleo" : "—",
        iconName: "verified",
        colorClass: "text-primary",
      },
      {
        label: "Picks VALUE",
        value: valueCount.toString(),
        trendLabel: valueCount > 0 ? "EV+" : "—",
        iconName: "stars",
        colorClass: "text-accent-amber",
      },
      {
        label: "Picks DREAMER",
        value: dreamerCount.toString(),
        trendLabel: dreamerCount > 0 ? "alto riesgo" : "—",
        iconName: "rocket",
        colorClass: "text-accent-magenta",
      },
    ],
    [dreamerCount, loading, proCount, total, valueCount],
  );

  return (
    <div className="flex h-full overflow-hidden">
      {/* Main Column */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* Controls */}
        <div className="p-6 border-b border-border bg-background/60">
          <div className="flex flex-col lg:flex-row lg:items-center gap-4 justify-between">
            <div>
              <h1 className="text-2xl font-bold text-foreground tracking-tight">
                Oportunidades de apuesta
              </h1>
              <p className="text-xs text-muted-foreground mt-1">
                Picks con valor esperado, clasificados por riesgo. Fuente: motor de
                recomendaciones.
              </p>
            </div>

            <div className="flex items-center gap-4">
              <div className="flex items-center gap-2 bg-muted border border-border px-3 py-2 rounded-xl">
                <span className="text-xs text-muted-foreground uppercase tracking-wider">
                  Bankroll
                </span>
                <input
                  type="number"
                  min={0}
                  value={bankroll}
                  onChange={(e) => setBankroll(Number(e.target.value))}
                  className="w-32 bg-transparent text-foreground font-mono text-sm outline-none"
                />
              </div>

              <button
                type="button"
                onClick={() => void fetchRecs()}
                className="px-4 py-2 rounded-xl bg-primary hover:bg-primary/85 text-primary-foreground text-sm font-bold transition-colors"
                disabled={loading}
              >
                {loading ? "Actualizando..." : "Actualizar"}
              </button>
            </div>
          </div>

          {/* Filters row */}
          <div className="mt-5 flex flex-col xl:flex-row xl:items-center gap-3">
            <div className="flex-1 flex items-center bg-muted border border-border rounded-xl px-4 py-2 group focus-within:border-primary">
              <Search
                className="text-muted-foreground group-focus-within:text-primary transition-colors"
                size={18}
              />
              <input
                type="text"
                placeholder="Buscar por equipos, liga o mercado..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="bg-transparent text-foreground w-full px-3 outline-none text-sm"
              />
            </div>

            <div className="flex items-center gap-3 flex-wrap">
              <div className="flex items-center gap-2 bg-muted border border-border px-3 py-2 rounded-xl">
                <SlidersHorizontal size={16} className="text-muted-foreground" />
                <span className="text-xs text-muted-foreground">Tipo</span>
                <select
                  value={typeFilter}
                  onChange={(e) => setTypeFilter(e.target.value as any)}
                  className="bg-transparent text-foreground text-sm outline-none"
                >
                  <option value="ALL">Todos</option>
                  <option value="PRO">PRO</option>
                  <option value="VALUE">VALUE</option>
                  <option value="DREAMER">DREAMER</option>
                </select>
              </div>

              <div className="flex items-center gap-2 bg-muted border border-border px-3 py-2 rounded-xl">
                <span className="text-xs text-muted-foreground">Orden</span>
                <select
                  value={sortKey}
                  onChange={(e) => setSortKey(e.target.value as SortKey)}
                  className="bg-transparent text-foreground text-sm outline-none"
                >
                  <option value="ev_desc">EV (alto)</option>
                  <option value="prob_desc">Prob IA (alta)</option>
                  <option value="odds_asc">Cuota (baja)</option>
                </select>
              </div>

              <div className="flex items-center gap-2 bg-muted border border-border px-3 py-2 rounded-xl">
                <span className="text-xs text-muted-foreground">Máx</span>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={cantidad}
                  onChange={(e) => setCantidad(Number(e.target.value))}
                  className="w-16 bg-transparent text-foreground font-mono text-sm outline-none"
                />
              </div>

              <div className="flex items-center gap-2 bg-muted border border-border px-3 py-2 rounded-xl">
                <span className="text-xs text-muted-foreground">Prob mín</span>
                <input
                  type="number"
                  step={0.05}
                  min={0}
                  max={1}
                  value={minProb}
                  onChange={(e) => setMinProb(Number(e.target.value))}
                  className="w-16 bg-transparent text-foreground font-mono text-sm outline-none"
                />
              </div>
            </div>
          </div>

          {hasPartidoContext && (
            <div className="mt-4 rounded-xl border border-primary/30 bg-primary/10 px-3 py-2 flex items-center justify-between gap-3">
              <p className="text-xs text-primary">
                Filtrando por partido
                {partidoContextLabel ? `: ${partidoContextLabel}` : ""}
                {validPartidoIdFilter != null ? ` (ID ${validPartidoIdFilter})` : ""}
              </p>
              <button
                type="button"
                className="text-xs font-semibold text-primary hover:text-primary/80"
                onClick={() => {
                  const next = new URLSearchParams(searchParams);
                  next.delete("partidoId");
                  next.delete("home");
                  next.delete("away");
                  setSearchParams(next);
                }}
              >
                Quitar filtro
              </button>
            </div>
          )}

          {error && (
            <div className="mt-4 bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
              {error}
            </div>
          )}
        </div>

        {/* Content */}
        <div className="flex-1 overflow-auto p-6 space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            {stats.map((stat) => (
              <StatCard key={stat.label} stat={stat} />
            ))}
          </div>

          <div className="flex justify-between items-center">
            <h2 className="text-lg font-bold text-foreground flex items-center gap-2">
              Feed de oportunidades
              <span className="px-2 py-0.5 rounded-full bg-muted border border-border text-muted-foreground text-xs">
                {filtered.length}
              </span>
            </h2>
            <div className="text-xs text-muted-foreground">
              {loading ? "Cargando" : payload ? "Actualizado" : "—"}
            </div>
          </div>

          <div className="space-y-4">
            {filtered.map((op) => (
              <OpportunityItem
                key={op.id}
                opportunity={op}
                isSelected={op.id === selectedId}
                onSelect={() => setSelectedId(op.id)}
                isFavorite={isFavorite(op.id)}
                onToggleFavorite={toggleFavorite}
              />
            ))}

            {!loading && filtered.length === 0 && (
              <div className="bg-muted border border-border rounded-2xl p-6 text-muted-foreground">
                {validPartidoIdFilter != null
                  ? "No hay recomendaciones disponibles para este partido (faltan datos o no pasa umbrales de riesgo)."
                  : "No hay oportunidades con los filtros actuales."}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Detail Panel (desktop) */}
      <aside className="hidden xl:block w-[420px] 2xl:w-[480px]">
        {selected ? (
          <DetailPanel
            opportunity={selected}
            onClose={() => setSelectedId(null)}
            onRegisterBet={handleRegisterBet}
            isFavorite={isFavorite(selected.id)}
            onToggleFavorite={toggleFavorite}
          />
        ) : (
          <div className="h-full border-l border-border flex items-center justify-center text-muted-foreground">
            Selecciona una oportunidad
          </div>
        )}
      </aside>

      {/* Detail Panel (mobile/tablet) */}
      {selected && (
        <div className="xl:hidden fixed inset-0 z-40 bg-black/60 p-4 flex items-end">
          <div className="w-full max-w-2xl mx-auto">
            <DetailPanel
              opportunity={selected}
              onClose={() => setSelectedId(null)}
              onRegisterBet={handleRegisterBet}
              isFavorite={isFavorite(selected.id)}
              onToggleFavorite={toggleFavorite}
              isMobile
            />
          </div>
        </div>
      )}
    </div>
  );
};
