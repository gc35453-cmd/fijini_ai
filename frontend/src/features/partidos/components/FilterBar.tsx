import React from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import type { MatchStatus } from "../viewModels";
import { formatDayLabel } from "../viewModels";

type StatusFilter = "ALL" | MatchStatus;

interface FilterBarProps {
  day: Date;
  onPrevDay: () => void;
  onNextDay: () => void;
  onToday: () => void;

  status: StatusFilter;
  onStatusChange: (s: StatusFilter) => void;

  search: string;
  onSearchChange: (v: string) => void;

  league: string;
  leagues: string[];
  onLeagueChange: (v: string) => void;
}

const chipBase =
  "px-4 py-2 text-xs font-bold rounded-full transition-colors active:scale-95";
const chipOn = "bg-panel-highlight text-white border border-[#262e54]";
const chipOff = "text-text-muted hover:text-white";

export const FilterBar: React.FC<FilterBarProps> = ({
  day,
  onPrevDay,
  onNextDay,
  onToday,
  status,
  onStatusChange,
  search,
  onSearchChange,
  league,
  leagues,
  onLeagueChange,
}) => {
  return (
    <div className="px-6 py-4">
      <div className="flex flex-col xl:flex-row items-start xl:items-center justify-between gap-4 bg-panel-dark p-3 rounded-2xl border border-[#262e54]">
        {/* Left: Date + Status */}
        <div className="flex flex-wrap items-center gap-3 w-full xl:w-auto">
          <div className="flex items-center bg-panel-highlight rounded-full p-1 pr-3 border border-[#262e54]">
            <button
              type="button"
              onClick={onToday}
              className="flex h-10 items-center justify-center px-4 rounded-full bg-primary hover:bg-primary-hover text-black text-xs font-bold transition-colors"
            >
              Hoy
            </button>

            <button
              type="button"
              onClick={onPrevDay}
              className="ml-2 w-9 h-9 rounded-full grid place-items-center bg-white/10 text-text-muted hover:text-white transition-colors"
              aria-label="Día anterior"
            >
              <ChevronLeft size={18} />
            </button>

            <span className="text-sm font-medium text-white px-3">
              {formatDayLabel(day)}
            </span>

            <button
              type="button"
              onClick={onNextDay}
              className="w-9 h-9 rounded-full grid place-items-center bg-white/10 text-text-muted hover:text-white transition-colors"
              aria-label="Día siguiente"
            >
              <ChevronRight size={18} />
            </button>
          </div>

          <div className="hidden sm:block h-8 w-px bg-[#262e54]" />

          <div className="flex bg-panel-highlight p-1 rounded-full border border-[#262e54] overflow-hidden">
            <button
              type="button"
              className={`${chipBase} ${status === "ALL" ? chipOn : chipOff}`}
              onClick={() => onStatusChange("ALL")}
            >
              Todos
            </button>
            <button
              type="button"
              className={`${chipBase} ${status === "LIVE" ? "bg-primary text-black" : chipOff}`}
              onClick={() => onStatusChange("LIVE")}
            >
              En vivo
            </button>
            <button
              type="button"
              className={`${chipBase} ${status === "SCHED" ? chipOn : chipOff}`}
              onClick={() => onStatusChange("SCHED")}
            >
              Próximos
            </button>
            <button
              type="button"
              className={`${chipBase} ${status === "ENDED" ? chipOn : chipOff}`}
              onClick={() => onStatusChange("ENDED")}
            >
              Finalizados
            </button>
          </div>

          <div className="hidden lg:block h-8 w-px bg-[#262e54]" />

          <div className="flex items-center gap-2 bg-panel-highlight border border-[#262e54] rounded-full px-3 py-2">
            <span className="text-xs text-text-muted">Liga</span>
            <select
              className="bg-transparent text-white text-sm outline-none"
              value={league}
              onChange={(e) => onLeagueChange(e.target.value)}
            >
              <option value="ALL">Todas</option>
              {leagues.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Right: Search */}
        <div className="w-full xl:w-[420px] flex items-center bg-panel-highlight border border-[#262e54] rounded-xl px-4 py-2 focus-within:border-primary">
          <Search size={18} className="text-text-muted" />
          <input
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Buscar equipos, liga o ID..."
            className="bg-transparent text-white w-full px-3 outline-none text-sm"
            type="text"
          />
        </div>
      </div>
    </div>
  );
};
