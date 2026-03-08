import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import apiClient from "../../lib/apiClient";
import { useLocalStorageState } from "../../hooks/useLocalStorage";
import type {
  ApuestasRecomendadasCategorizadas,
  ApuestaRecomendada,
  AnalisisHistorialResponse,
  SystemInfoResponse,
} from "../../types";
import {
  DashboardCategoryCard,
  DashboardOpportunity,
  DashboardRecentItem,
  DashboardStatMetric,
  AccentColor,
} from "./dashboardTypes";
import { DashboardStatCard } from "./components/DashboardStatCard";
import { DashboardActionCard } from "./components/DashboardActionCard";
import { DashboardOpportunitiesTable } from "./components/DashboardOpportunitiesTable";
import { DashboardPerformanceChart } from "./components/DashboardPerformanceChart";
import { DashboardRecentResults } from "./components/DashboardRecentResults";

const BANKROLL_KEY = "fijini.bankroll";
const FAVORITES_KEY = "fijini.favorites.v1";
const DASHBOARD_TIMEOUT_MS = 7000;

const safeNumber = (value: unknown, fallback = 0) => {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : fallback;
};

const formatCurrency = (n: number) => {
  // Nota: se mantiene en USD como referencia visual (puedes cambiarlo a ARS si querés).
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

const parseTeams = (match: string) => {
  const cleaned = (match || "").trim();

  // Formatos comunes: "A vs B", "A v B", "A - B", "A vs. B"
  const separators = [" vs ", " vs. ", " v ", " - ", " vs "];
  for (const sep of separators) {
    if (cleaned.includes(sep)) {
      const [homeTeam, awayTeam] = cleaned.split(sep).map((s) => s.trim()).filter(Boolean);
      if (homeTeam && awayTeam) return { homeTeam, awayTeam };
    }
  }

  return { homeTeam: cleaned || "—", awayTeam: "" };
};

const pickAccentByCategory = (category: "pro" | "valor" | "sonadoras"): AccentColor => {
  if (category === "pro") return "primary";
  if (category === "valor") return "accent-amber";
  return "accent-red";
};

const toOpportunity = (
  bet: ApuestaRecomendada,
  category: "pro" | "valor" | "sonadoras",
  bankroll: number
): DashboardOpportunity => {
  const { homeTeam, awayTeam } = parseTeams(bet.partido);

  const probPct = Math.max(0, Math.min(100, safeNumber(bet.probabilidad, 0) * 100));
  const cuota = Math.max(1.01, safeNumber(bet.cuota, 1.01));

  // EV: si el backend lo provee (bet.ev), lo usamos. Si no, usamos un estimado por unidad: (p*cuota - 1).
  const ev =
    bet.ev != null
      ? safeNumber(bet.ev, 0)
      : safeNumber(bet.probabilidad, 0) * cuota - 1;

  const unitPercent = Math.max(0, safeNumber(bet.stake_sugerido, 0));
  const stake = bankroll * (unitPercent / 100);

  return {
    id: String(bet.id),
    homeTeam,
    awayTeam,
    league: bet.liga || bet.origen || "—",
    time: "",
    pick: `${bet.mercado}: ${bet.pick}`,
    odds: cuota,
    prob: probPct,
    ev,
    stake,
    unitPercent,
    color: pickAccentByCategory(category),
  };
};

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();

  const [systemInfo, setSystemInfo] = useState<SystemInfoResponse | null>(null);
  const [analisisStats, setAnalisisStats] = useState<any>(null);
  const [recs, setRecs] = useState<ApuestasRecomendadasCategorizadas | null>(null);
  const [recentAnalisis, setRecentAnalisis] = useState<AnalisisHistorialResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const inFlightRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);

  const [bankrollInput, setBankrollInput] = useState<string>(() => {
    const saved = localStorage.getItem(BANKROLL_KEY);
    return saved ?? "1000";
  });

  const bankroll = useMemo(() => {
    const n = safeNumber(bankrollInput, 1000);
    return Math.max(0, n);
  }, [bankrollInput]);

  useEffect(() => {
    localStorage.setItem(BANKROLL_KEY, String(bankroll));
  }, [bankroll]);

  const [favorites, setFavorites] = useLocalStorageState<string[]>(FAVORITES_KEY, []);

  const favoriteIds = useMemo(() => new Set(favorites), [favorites]);

  const handleToggleFavorite = (id: string) => {
    setFavorites((prev) =>
      prev.includes(id) ? prev.filter((fav) => fav !== id) : [...prev, id],
    );
  };

  const loadDashboard = useCallback(async () => {
    if (inFlightRef.current) {
      if (abortRef.current?.signal.aborted) {
        inFlightRef.current = false;
      } else {
        return;
      }
    }
    inFlightRef.current = true;

    setLoading(true);
    setError(null);

    const controller = new AbortController();
    abortRef.current?.abort();
    abortRef.current = controller;

    let didTimeout = false;
    const t = setTimeout(() => {
      didTimeout = true;
      controller.abort();
    }, DASHBOARD_TIMEOUT_MS);
    try {
      const [info, stats, categorizadas, recent] = await Promise.all([
        apiClient.get<SystemInfoResponse>("/system/info", { signal: controller.signal }),
        apiClient.get<any>("/analisis/stats/resumen", { signal: controller.signal }),
        apiClient.get<ApuestasRecomendadasCategorizadas>("/apuestas/recomendar/categorizadas", {
          params: { cantidad: 30 },
          signal: controller.signal,
        }),
        apiClient.get<AnalisisHistorialResponse>("/analisis/historial", {
          params: { page: 1, page_size: 4 },
          signal: controller.signal,
        }),
      ]);

      if (!isMountedRef.current) return;
      setSystemInfo(info.data);
      setAnalisisStats(stats.data);
      setRecs(categorizadas.data);
      setRecentAnalisis(recent.data);
    } catch (e: any) {
      if (!isMountedRef.current) return;
      if (controller.signal.aborted && !didTimeout) return;
      console.error(e);
      setError("No se pudo cargar el dashboard. Verificá el backend y tu sesión.");
    } finally {
      clearTimeout(t);
      const isCurrent = abortRef.current === controller;
      if (isCurrent) {
        abortRef.current = null;
        inFlightRef.current = false;
      }
      if (!isMountedRef.current || !isCurrent) return;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    isMountedRef.current = true;
    void loadDashboard();
    return () => {
      isMountedRef.current = false;
      abortRef.current?.abort();
    };
  }, [loadDashboard]);

  const counts = {
    pro: recs?.pro?.length ?? 0,
    valor: recs?.valor?.length ?? 0,
    sonadoras: recs?.sonadoras?.length ?? 0,
  };

  const totalRecs = counts.pro + counts.valor + counts.sonadoras;

  const statCards: DashboardStatMetric[] = [
    {
      label: "Bankroll",
      value: formatCurrency(bankroll),
      icon: "account_balance_wallet",
      subValue: "Editable",
    },
    {
      label: "Apuestas recomendadas",
      value: String(totalRecs),
      icon: "verified",
      subValue: `Pro ${counts.pro} • Valor ${counts.valor} • Soñadoras ${counts.sonadoras}`,
      isPositive: true,
      subIcon: "auto_awesome",
    },
    {
      label: "Confianza promedio",
      value:
        analisisStats?.confianza_promedio != null
          ? `${(safeNumber(analisisStats.confianza_promedio, 0) * 100).toFixed(1)}%`
          : "—",
      icon: "target",
      progress:
        analisisStats?.confianza_promedio != null
          ? safeNumber(analisisStats.confianza_promedio, 0) * 100
          : undefined,
      highlightColor: "primary",
    },
    {
      label: "Partidos en DB",
      value: String(systemInfo?.estadisticas.partidos_registrados ?? 0),
      icon: "sports_soccer",
      subValue: `Análisis: ${systemInfo?.estadisticas.analisis_realizados ?? 0}`,
    },
  ];

  const categoryCards: DashboardCategoryCard[] = [
    {
      title: "Pro",
      count: counts.pro,
      subtitle: "disponibles",
      type: "pro",
      icon: "verified",
      tag: "Alta conf.",
    },
    {
      title: "Valor",
      count: counts.valor,
      subtitle: "disponibles",
      type: "valor",
      icon: "lightbulb",
      tag: "Riesgo medio",
    },
    {
      title: "Soñadoras",
      count: counts.sonadoras,
      subtitle: "disponibles",
      type: "sonadoras",
      icon: "rocket_launch",
      tag: "Cuotas altas",
    },
  ];

  const opportunities: DashboardOpportunity[] = useMemo(() => {
    if (!recs) return [];

    const items: { bet: ApuestaRecomendada; cat: "pro" | "valor" | "sonadoras" }[] = [
      ...recs.pro.map((bet) => ({ bet, cat: "pro" as const })),
      ...recs.valor.map((bet) => ({ bet, cat: "valor" as const })),
      ...recs.sonadoras.map((bet) => ({ bet, cat: "sonadoras" as const })),
    ];

    // Orden: EV desc (si existe), luego prob desc.
    items.sort((a, b) => {
      const evA = a.bet.ev != null ? safeNumber(a.bet.ev, 0) : safeNumber(a.bet.probabilidad, 0) * safeNumber(a.bet.cuota, 1.01) - 1;
      const evB = b.bet.ev != null ? safeNumber(b.bet.ev, 0) : safeNumber(b.bet.probabilidad, 0) * safeNumber(b.bet.cuota, 1.01) - 1;
      if (evB !== evA) return evB - evA;
      return safeNumber(b.bet.probabilidad, 0) - safeNumber(a.bet.probabilidad, 0);
    });

    return items.slice(0, 8).map(({ bet, cat }) => toOpportunity(bet, cat, bankroll));
  }, [recs, bankroll]);

  const recentItems: DashboardRecentItem[] = useMemo(() => {
    const list = recentAnalisis?.analisis ?? [];
    return list.slice(0, 4).map((a) => ({
      id: String(a.id),
      match: `${a.local} vs. ${a.visitante}`,
      leagueShort: "ANL",
      prediction: a.recomendacion || "—",
      result: "pending" as const,
    }));
  }, [recentAnalisis]);

  const onCategoryClick = (type: DashboardCategoryCard["type"]) => {
    // Si en el futuro querés filtrar por categoría en /apuestas, ya queda el query listo.
    navigate(`/apuestas?categoria=${encodeURIComponent(type)}`);
  };

  return (
    <div className="flex flex-col gap-6">
      {/* Header interno del dashboard */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-foreground">Dashboard</h1>
          <p className="text-sm text-muted-foreground">
            Resumen del día, oportunidades destacadas y estado general del sistema.
          </p>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
          <div className="flex items-center gap-2 rounded-full bg-card border border-border px-3 py-1.5">
            <div className={`h-2 w-2 rounded-full ${error ? "bg-accent-red" : "bg-primary"} animate-pulse`} />
            <span className="text-xs font-medium text-muted-foreground">
              {error ? "Backend: Error" : "Backend: Online"}
              {systemInfo?.version ? ` • v${systemInfo.version}` : ""}
            </span>
          </div>

          <div className="flex items-center gap-2 rounded-full bg-card border border-border px-3 py-1.5">
            <span className="material-symbols-outlined text-[18px] text-primary">account_balance_wallet</span>
            <input
              value={bankrollInput}
              onChange={(e) => setBankrollInput(e.target.value)}
              type="number"
              min={0}
              step={10}
              className="w-32 bg-transparent text-sm text-foreground outline-none"
              placeholder="Bankroll"
            />
            <span className="text-xs text-muted-foreground">USD</span>
          </div>
        </div>
      </div>

      {loading && (
        <div className="rounded-2xl bg-card border border-border p-6 text-sm text-muted-foreground">
          Cargando información del dashboard...
        </div>
      )}

      {error && (
        <div className="rounded-2xl bg-card border border-accent-red/30 p-6 text-sm text-muted-foreground flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4" role="alert">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void loadDashboard()}
            disabled={loading}
            className="inline-flex items-center justify-center rounded-full bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-bold px-4 py-2 transition-colors disabled:opacity-70"
          >
            Reintentar
          </button>
        </div>
      )}

      {/* Top Stats Row */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 stagger-children">
        {statCards.map((stat, index) => (
          <DashboardStatCard key={index} stat={stat} />
        ))}
      </div>

      {/* Quick Actions Row */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 stagger-children">
        {categoryCards.map((cat) => (
          <DashboardActionCard key={cat.type} category={cat} onClick={onCategoryClick} />
        ))}
      </div>

      {/* Main Content Split */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 animate-fade-up" style={{ animationDelay: "200ms" }}>
        <DashboardOpportunitiesTable
          opportunities={opportunities}
          onViewAll={() => navigate("/apuestas")}
          onAdd={handleToggleFavorite}
          favoriteIds={favoriteIds}
        />

        <div className="flex flex-col gap-6">
          <DashboardPerformanceChart />
          <DashboardRecentResults results={recentItems} />
        </div>
      </div>

      {/* Footer micro */}
      <div className="text-xs text-muted-foreground">
        Último análisis: {systemInfo?.ultimo_analisis ? `${systemInfo.ultimo_analisis.partido} (${new Date(systemInfo.ultimo_analisis.fecha).toLocaleString()})` : "—"}
      </div>
    </div>
  );
};
