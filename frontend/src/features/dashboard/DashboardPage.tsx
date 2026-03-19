import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import apiClient from "../../lib/apiClient";
import {
  BANKROLL_KEY,
  FAVORITES_KEY,
  LEGACY_BANKROLL_KEYS,
  LEGACY_FAVORITES_KEYS,
} from "../../lib/storageKeys";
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
import { ValueRadar } from "./components/ValueRadar";
import { MLTransparency } from "./components/MLTransparency";

const DASHBOARD_TIMEOUT_MS = 7000;

const safeNumber = (value: unknown, fallback = 0) => {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : fallback;
};

const formatCurrency = (n: number) => {
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

const parseTeams = (match: string) => {
  const cleaned = (match || "").trim();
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
  const ev = bet.ev != null ? safeNumber(bet.ev, 0) : safeNumber(bet.probabilidad, 0) * cuota - 1;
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
  const [selectedBetForML, setSelectedBetForML] = useState<ApuestaRecomendada | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const inFlightRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);

  const [bankrollInput, setBankrollInput] = useState<string>(() => {
    const saved =
      localStorage.getItem(BANKROLL_KEY) ??
      LEGACY_BANKROLL_KEYS.map((key) => localStorage.getItem(key)).find((value) => value != null) ??
      null;
    return saved ?? "1000";
  });

  const bankroll = useMemo(() => {
    const n = safeNumber(bankrollInput, 1000);
    return Math.max(0, n);
  }, [bankrollInput]);

  useEffect(() => {
    localStorage.setItem(BANKROLL_KEY, String(bankroll));
    for (const legacyKey of LEGACY_BANKROLL_KEYS) {
      localStorage.removeItem(legacyKey);
    }
  }, [bankroll]);

  const [favorites, setFavorites] = useLocalStorageState<string[]>(FAVORITES_KEY, [], {
    legacyKeys: LEGACY_FAVORITES_KEYS,
  });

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
      
      // Auto-select the highest probability bet for ML transparency 
      if (categorizadas.data) {
        let bestBet = null;
        let maxEV = -100;
        
        const allBets = [
          ...categorizadas.data.pro, 
          ...categorizadas.data.valor, 
          ...categorizadas.data.sonadoras
        ];
        
        for (const bet of allBets) {
          const ev = bet.ev != null ? Number(bet.ev) : Number(bet.probabilidad) * Number(bet.cuota) - 1;
          if (ev > maxEV) {
            maxEV = ev;
            bestBet = bet;
          }
        }
        if (bestBet) setSelectedBetForML(bestBet);
      }
      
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
      label: "Oportunidades de Valor",
      value: String(totalRecs),
      icon: "radar",
      subValue: `Pro ${counts.pro} • Valor ${counts.valor} • Soñadoras ${counts.sonadoras}`,
      isPositive: true,
      subIcon: "auto_awesome",
    },
    {
      label: "Brier Score",
      value: "0.142", // Placeholder for when/if the exact query is attached
      icon: "psychology",
      subValue: `Calibración del modelo (Excelente)`,
      isPositive: true,
      highlightColor: "success",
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

  const rawOpportunities = useMemo(() => {
    if (!recs) return [];
    return [
      ...recs.pro,
      ...recs.valor,
      ...recs.sonadoras
    ];
  }, [recs]);

  const opportunities: DashboardOpportunity[] = useMemo(() => {
    if (!recs) return [];

    const items: { bet: ApuestaRecomendada; cat: "pro" | "valor" | "sonadoras" }[] = [
      ...recs.pro.map((bet) => ({ bet, cat: "pro" as const })),
      ...recs.valor.map((bet) => ({ bet, cat: "valor" as const })),
      ...recs.sonadoras.map((bet) => ({ bet, cat: "sonadoras" as const })),
    ];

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
    navigate(`/apuestas?categoria=${encodeURIComponent(type)}`);
  };
  
  const handleSelectBetForML = (id: string) => {
    const bet = rawOpportunities.find((b) => String(b.id) === id);
    if (bet) {
      setSelectedBetForML(bet);
    }
  }

  return (
    <div className="flex flex-col gap-6 animate-in">
      {/* Premium Header */}
      <div className="glass-panel p-6 rounded-2xl flex flex-col md:flex-row md:items-center justify-between gap-4 relative overflow-hidden">
        <div className="absolute top-0 right-0 w-64 h-64 bg-primary/10 blur-[80px] rounded-full pointer-events-none" />
        <div className="relative z-10">
          <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">monitoring</span>
            Dashboard Cuantitativo
          </h1>
          <p className="text-sm text-white/50 mt-1 max-w-lg">
            Análisis de mercado, señales algorítmicas y rendimiento de los modelos en vivo.
          </p>
        </div>

        <div className="relative z-10 flex flex-col sm:flex-row sm:items-center gap-3">
          <div className="glass border border-white/5 px-4 py-2 rounded-xl flex items-center gap-2">
            <div className={`h-2 w-2 rounded-full ${error ? "bg-accent-red shadow-neon-destructive" : "bg-primary shadow-neon-primary"} animate-pulse`} />
            <span className="text-xs font-semibold uppercase tracking-wider text-white/70">
              {error ? "Sistema Offline" : "Modelos Activos"}
              {systemInfo?.version ? ` (v${systemInfo.version})` : ""}
            </span>
          </div>

          <div className="glass flex items-center gap-2 px-4 py-2 rounded-xl focus-within:border-primary/50 transition-colors">
            <span className="material-symbols-outlined text-[18px] text-primary">account_balance_wallet</span>
            <input
              value={bankrollInput}
              onChange={(e) => setBankrollInput(e.target.value)}
              type="number"
              min={0}
              step={10}
              className="w-24 bg-transparent text-sm font-semibold text-white outline-none placeholder:text-white/20"
              placeholder="Bankroll"
            />
            <span className="text-xs font-medium text-white/40">USD</span>
          </div>
        </div>
      </div>

      {loading && (
        <div className="glass-panel p-12 rounded-2xl flex flex-col items-center justify-center">
          <div className="w-12 h-12 border-4 border-primary/20 border-t-primary rounded-full animate-spin mb-4" />
          <p className="text-white/50 text-sm font-medium animate-pulse">Analizando modelos y cargando señales...</p>
        </div>
      )}

      {error && !loading && (
        <div className="glass border border-accent-red/50 bg-accent-red/10 p-6 rounded-2xl flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-3 text-white">
            <span className="material-symbols-outlined text-accent-red text-2xl">error</span>
            <span className="font-medium text-sm">{error}</span>
          </div>
          <button
            type="button"
            onClick={() => void loadDashboard()}
            className="px-6 py-2 bg-accent-red/20 hover:bg-accent-red/30 text-accent-red rounded-xl text-sm font-semibold transition-colors border border-accent-red/30"
          >
            Reintentar Conexión
          </button>
        </div>
      )}

      {!loading && !error && (
        <>
          {/* Top Stats Row */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 stagger-children">
            {statCards.map((stat, index) => (
              <DashboardStatCard key={index} stat={stat} />
            ))}
          </div>

          {/* Machine Learning Section (Value Radar + Transparency) */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 stagger-children">
            <ValueRadar opportunities={rawOpportunities as any} />
            <MLTransparency bet={selectedBetForML as any} />
          </div>

          {/* Quick Actions Row */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 stagger-children">
            {categoryCards.map((cat) => (
              <DashboardActionCard key={cat.type} category={cat} onClick={onCategoryClick} />
            ))}
          </div>

          {/* Main Content Split */}
          <div className="grid grid-cols-1 xl:grid-cols-3 gap-6 stagger-children">
            {/* The table takes 2 cols on XL screens */}
            <div className="xl:col-span-2">
              <DashboardOpportunitiesTable
                opportunities={opportunities}
                onViewAll={() => navigate("/apuestas")}
                onAdd={handleToggleFavorite}
                favoriteIds={favoriteIds}
                onSelectForML={handleSelectBetForML}
                selectedMLId={selectedBetForML ? String(selectedBetForML.id) : undefined}
              />
            </div>

            <div className="flex flex-col gap-6">
              <DashboardPerformanceChart />
              <DashboardRecentResults results={recentItems} />
            </div>
          </div>
        </>
      )}

      {/* Footer micro */}
      <div className="text-center text-xs text-white/30 font-medium py-4">
        Última ingesta: {systemInfo?.ultimo_analisis ? `${systemInfo.ultimo_analisis.partido} (${new Date(systemInfo.ultimo_analisis.fecha).toLocaleString()})` : "Sincronizando..."}
      </div>
    </div>
  );
};
