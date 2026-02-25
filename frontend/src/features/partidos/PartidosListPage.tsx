import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "../../hooks/useApi";
import type { PartidoResponse } from "../../types";
import { Header } from "./components/Header";
import { FilterBar } from "./components/FilterBar";
import { MatchRow } from "./components/MatchRow";
import { DetailPanel } from "./components/DetailPanel";
import { toMatchVM, utcTodayIsoDay, shiftUtcIsoDay, type MatchVM } from "./viewModels";
import { filterMatches, resolveEffectiveOperatingDay, type StatusFilter } from "./listLogic";
const DEFAULT_LEAGUE = "Bundesliga";

function apiErrorDetail(error: unknown, fallback: string): string {
  const e = error as any;
  return (
    e?.data?.detail ||
    e?.response?.data?.detail ||
    e?.message ||
    fallback
  );
}

export const PartidosListPage: React.FC = () => {
  const api = useApi();
  const navigate = useNavigate();

  const [raw, setRaw] = useState<PartidoResponse[]>([]);
  const [leagues, setLeagues] = useState<string[]>([DEFAULT_LEAGUE]);
  const [selectedLeague, setSelectedLeague] = useState<string>(DEFAULT_LEAGUE);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [operatingDayUtc, setOperatingDayUtc] = useState<string>(() => utcTodayIsoDay());
  const [status, setStatus] = useState<StatusFilter>("LIVE");
  const [search, setSearch] = useState<string>("");

  // Manage selected match by it's ID
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const todayUtc = utcTodayIsoDay();
  const effectiveOperatingDayUtc = resolveEffectiveOperatingDay(operatingDayUtc, status, todayUtc);
  const lockOperatingDayToToday = status === "LIVE";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params: Record<string, string | number> = { limit: 300 };
      if (selectedLeague.trim()) {
        params.liga = selectedLeague.trim();
      }
      params.fecha_operativa = effectiveOperatingDayUtc;
      const res = await api.get<PartidoResponse[]>("/partidos", { params });
      setRaw(Array.isArray(res.data) ? res.data : []);
    } catch (e: any) {
      setError(apiErrorDetail(e, "Error al cargar partidos"));
      setRaw([]);
    } finally {
      setLoading(false);
    }
  }, [api, selectedLeague, effectiveOperatingDayUtc]);

  const loadLeagues = useCallback(async () => {
    try {
      const res = await api.get<string[]>("/partidos/ligas");
      const incoming = Array.isArray(res.data) ? res.data : [];
      const unique = Array.from(
        new Set(
          incoming
            .map((x) => String(x ?? "").trim())
            .filter(Boolean),
        ),
      );
      if (!unique.some((x) => x.toLowerCase().includes("bundesliga"))) {
        unique.unshift(DEFAULT_LEAGUE);
      }
      unique.sort((a, b) => a.localeCompare(b));
      const defaultLeague =
        unique.find((x) => x.toLowerCase().includes("bundesliga")) ??
        unique[0] ??
        DEFAULT_LEAGUE;
      const ordered = [defaultLeague, ...unique.filter((x) => x !== defaultLeague)];
      setLeagues(ordered);
      setSelectedLeague((prev) => (ordered.includes(prev) ? prev : defaultLeague));
    } catch {
      setLeagues([DEFAULT_LEAGUE]);
      setSelectedLeague((prev) => prev || DEFAULT_LEAGUE);
    }
  }, [api]);

  useEffect(() => {
    void loadLeagues();
  }, [loadLeagues]);

  useEffect(() => {
    // Debounce 300ms to underload backend petitions
    const handle = setTimeout(() => {
      void load();
    }, 300)

    return () => clearTimeout(handle);
  }, [load]);

  const matches: MatchVM[] = useMemo(() => raw.map((p) => toMatchVM(p)), [raw]);

  const filtered = useMemo(() => {
    return filterMatches(matches, {
      operatingDayUtc: effectiveOperatingDayUtc,
      statusFilter: status,
      search,
    });
  }, [matches, effectiveOperatingDayUtc, status, search]);

  const selected = useMemo(
    () => (selectedId ? filtered.find((m) => m.id === selectedId) ?? null : null),
    [filtered, selectedId]
  );

  // Auto-select first item (prefer LIVE), or clear selection when empty.
  useEffect(() => {
    if (filtered.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }

    const stillVisible = selectedId != null && filtered.some((m) => m.id === selectedId);
    if (stillVisible) return;

    const firstLive = filtered.find((m) => m.status === "LIVE") ?? filtered[0];
    setSelectedId(firstLive.id);
  }, [filtered]);

  const onPrevDay = () => {
    if (lockOperatingDayToToday) return;
    setOperatingDayUtc((d) => shiftUtcIsoDay(d, -1));
  };
  const onNextDay = () => {
    if (lockOperatingDayToToday) return;
    setOperatingDayUtc((d) => shiftUtcIsoDay(d, 1));
  };
  const onToday = () => {
    setOperatingDayUtc(todayUtc);
  };

  const onStatusChange = useCallback((next: StatusFilter) => {
    setStatus(next);
    if (next === "LIVE" && operatingDayUtc !== todayUtc) {
      setOperatingDayUtc(todayUtc);
    }
  }, [operatingDayUtc, todayUtc]);

  const openOportunidades = useCallback(
    (match: MatchVM) => {
      const params = new URLSearchParams();
      params.set("partidoId", String(match.id));
      params.set("home", match.homeTeam.name);
      params.set("away", match.awayTeam.name);
      navigate(`/apuestas?${params.toString()}`);
    },
    [navigate],
  );

  return (
    <div className="flex h-full overflow-hidden">
      <div className="flex-1 flex flex-col overflow-hidden">
        <Header
          onRefresh={load}
          isRefreshing={loading}
          title={`Partidos ${selectedLeague}`}
          subtitle={`Día operativo UTC: ${effectiveOperatingDayUtc}.`}
        />

        <FilterBar
          operatingDayUtc={effectiveOperatingDayUtc}
          todayUtc={todayUtc}
          lockOperatingDayToToday={lockOperatingDayToToday}
          onPrevDay={onPrevDay}
          onNextDay={onNextDay}
          onToday={onToday}
          status={status}
          onStatusChange={onStatusChange}
          league={selectedLeague}
          leagues={leagues}
          onLeagueChange={setSelectedLeague}
          search={search}
          onSearchChange={setSearch}
        />

        {error && (
          <div className="px-6">
            <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
              {error}
            </div>
          </div>
        )}

        <div className="flex-1 overflow-auto px-6 pb-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-bold text-foreground">
              Partidos{" "}
              <span className="ml-2 px-2 py-0.5 rounded-full bg-muted border border-border text-muted-foreground text-xs">
                {filtered.length}
              </span>
            </h2>

            <div className="text-xs text-muted-foreground">
              {loading ? "Cargando..." : "Actualizado"}
            </div>
          </div>

          <div className="space-y-3">
            {filtered.map((m) => (
              <MatchRow
                key={m.id}
                match={m}
                isSelected={m.id === selectedId}
                onSelect={() => setSelectedId(m.id)}
              />
            ))}

            {!loading && filtered.length === 0 && (
              <div className="bg-muted border border-border rounded-2xl p-6 text-muted-foreground">
                No hay partidos de {selectedLeague} para los filtros seleccionados.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Detail Panel desktop */}
      <aside className="hidden xl:block w-[420px] 2xl:w-[480px]">
        <DetailPanel
          match={selected}
          onClose={() => setSelectedId(null)}
          onOpenDetalle={(id) => navigate(`/partidos/${id}`)}
          onOpenOportunidades={openOportunidades}
        />
      </aside>

      {/* Detail Panel mobile */}
      {selected && (
        <div className="xl:hidden fixed inset-0 z-40 bg-black/60 p-4 flex items-end">
          <div className="w-full max-w-2xl mx-auto">
            <DetailPanel
              match={selected}
              onClose={() => setSelectedId(null)}
              onOpenDetalle={(id) => navigate(`/partidos/${id}`)}
              onOpenOportunidades={openOportunidades}
              isMobile
            />
          </div>
        </div>
      )}
    </div>
  );
};
