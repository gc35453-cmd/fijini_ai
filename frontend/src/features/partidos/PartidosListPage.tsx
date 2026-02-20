import React, { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "../../hooks/useApi";
import type { PartidoResponse } from "../../types";
import { Header } from "./components/Header";
import { FilterBar } from "./components/FilterBar";
import { MatchRow } from "./components/MatchRow";
import { DetailPanel } from "./components/DetailPanel";
import { sameDay, toMatchVM, type MatchVM, type MatchStatus } from "./viewModels";

type StatusFilter = "ALL" | MatchStatus;

export const PartidosListPage: React.FC = () => {
  const api = useApi();
  const navigate = useNavigate();

  const [raw, setRaw] = useState<PartidoResponse[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [day, setDay] = useState<Date>(() => new Date());
  const [status, setStatus] = useState<StatusFilter>("ALL");
  const [search, setSearch] = useState<string>("");
  const [league, setLeague] = useState<string>("ALL");

  const [selectedId, setSelectedId] = useState<number | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get<PartidoResponse[]>("/partidos-admin/partidos");
      setRaw(Array.isArray(res.data) ? res.data : []);
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? "Error al cargar partidos");
      setRaw([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const now = useMemo(() => new Date(), [raw.length]); // recalcular cuando cambie data
  const matches: MatchVM[] = useMemo(() => raw.map((p) => toMatchVM(p, now)), [raw, now]);

  const leagues = useMemo(() => {
    const s = new Set<string>();
    for (const m of matches) if (m.league && m.league !== "—") s.add(m.league);
    return Array.from(s).sort((a, b) => a.localeCompare(b));
  }, [matches]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return matches
      .filter((m) => {
        // day filter: if kickoff missing, keep it (admin stored w/out date)
        if (m.kickoff && !sameDay(m.kickoff, day)) return false;
        if (status !== "ALL" && m.status !== status) return false;
        if (league !== "ALL" && m.league !== league) return false;
        if (!q) return true;

        const hay = [
          m.homeTeam.name,
          m.awayTeam.name,
          m.league,
          String(m.raw.match_id ?? ""),
          String(m.id),
        ]
          .join(" ")
          .toLowerCase();

        return hay.includes(q);
      })
      // live first, then scheduled, then ended, then by kickoff time
      .sort((a, b) => {
        const prio = (s: MatchStatus) => (s === "LIVE" ? 0 : s === "SCHED" ? 1 : 2);
        const dp = prio(a.status) - prio(b.status);
        if (dp !== 0) return dp;
        const ta = a.kickoff ? a.kickoff.getTime() : 0;
        const tb = b.kickoff ? b.kickoff.getTime() : 0;
        return ta - tb;
      });
  }, [matches, day, status, league, search]);

  const selected = useMemo(
    () => (selectedId ? matches.find((m) => m.id === selectedId) ?? null : null),
    [matches, selectedId]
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
  }, [filtered, selectedId]);

  const onPrevDay = () => setDay((d) => new Date(d.getFullYear(), d.getMonth(), d.getDate() - 1));
  const onNextDay = () => setDay((d) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1));
  const onToday = () => setDay(new Date());

  return (
    <div className="flex h-full overflow-hidden">
      <div className="flex-1 flex flex-col overflow-hidden">
        <Header onRefresh={load} isRefreshing={loading} />

        <FilterBar
          day={day}
          onPrevDay={onPrevDay}
          onNextDay={onNextDay}
          onToday={onToday}
          status={status}
          onStatusChange={setStatus}
          search={search}
          onSearchChange={setSearch}
          league={league}
          leagues={leagues}
          onLeagueChange={setLeague}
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
                No hay partidos para los filtros seleccionados.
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
              isMobile
            />
          </div>
        </div>
      )}
    </div>
  );
};
