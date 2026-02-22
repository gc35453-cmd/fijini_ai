import React from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import type { MatchStatus } from "../viewModels";
import { formatDayLabel } from "../viewModels";

type StatusFilter = MatchStatus;

interface FilterBarProps {
  day: Date;
  dayFilterEnabled: boolean;
  onPrevDay: () => void;
  onNextDay: () => void;
  onToday: () => void;
  onShowAllDays: () => void;

  status: StatusFilter;
  onStatusChange: (s: StatusFilter) => void;

  league: string;
  leagues: string[];
  onLeagueChange: (v: string) => void;

  search: string;
  onSearchChange: (v: string) => void;
}

const chipBase =
  "px-4 py-2 text-xs font-bold rounded-full transition-colors active:scale-95";
const chipOn = "bg-secondary text-foreground border border-border";
const chipOff = "text-muted-foreground hover:text-foreground";

export const FilterBar: React.FC<FilterBarProps> = ({
  day,
  dayFilterEnabled,
  onPrevDay,
  onNextDay,
  onToday,
  onShowAllDays,
  status,
  onStatusChange,
  league,
  leagues,
  onLeagueChange,
  search,
  onSearchChange,
}) => {
  return (
    <div className="px-6 py-4">
      <div className="flex flex-col xl:flex-row items-start xl:items-center justify-between gap-4 bg-muted p-3 rounded-2xl border border-border">
        {/* Left: Date + Status */}
        <div className="flex flex-wrap items-center gap-3 w-full xl:w-auto">
          <div className="flex items-center bg-secondary rounded-full p-1 pr-3 border border-border">
            <button
              type="button"
              onClick={onShowAllDays}
              className={[
                "flex h-10 items-center justify-center px-4 rounded-full text-xs font-bold transition-colors",
                !dayFilterEnabled
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              ].join(" ")}
            >
              Todas fechas
            </button>

            <button
              type="button"
              onClick={onToday}
              className={[
                "ml-1 flex h-10 items-center justify-center px-4 rounded-full text-xs font-bold transition-colors",
                dayFilterEnabled
                  ? "bg-primary hover:bg-primary/85 text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              ].join(" ")}
            >
              Hoy
            </button>

            <button
              type="button"
              onClick={onPrevDay}
              className="ml-2 w-9 h-9 rounded-full grid place-items-center bg-accent text-muted-foreground hover:text-foreground transition-colors"
              aria-label="Día anterior"
            >
              <ChevronLeft size={18} />
            </button>

            <span className="text-sm font-medium text-foreground px-3">
              {dayFilterEnabled ? formatDayLabel(day) : "Todos los días"}
            </span>

            <button
              type="button"
              onClick={onNextDay}
              className="w-9 h-9 rounded-full grid place-items-center bg-accent text-muted-foreground hover:text-foreground transition-colors"
              aria-label="Día siguiente"
            >
              <ChevronRight size={18} />
            </button>
          </div>

          <div className="hidden sm:block h-8 w-px bg-border" />

          <div className="flex bg-secondary p-1 rounded-full border border-border overflow-hidden">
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
            <button
              type="button"
              className={`${chipBase} ${status === "LIVE" ? "bg-primary text-primary-foreground" : chipOff}`}
              onClick={() => onStatusChange("LIVE")}
            >
              En vivo
            </button>
          </div>

          <div className="hidden lg:block h-8 w-px bg-border" />

          <div className="flex items-center gap-2 bg-secondary border border-border rounded-full px-3 py-2">
            <span className="text-xs text-muted-foreground">Liga</span>
            <select
              className="bg-transparent text-foreground text-sm outline-none"
              value={league}
              onChange={(e) => onLeagueChange(e.target.value)}
            >
              {leagues.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Right: Search */}
        <div className="w-full xl:w-[420px] flex items-center bg-secondary border border-border rounded-xl px-4 py-2 focus-within:border-primary">
          <Search size={18} className="text-muted-foreground" />
          <input
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Buscar equipos, liga o ID..."
            className="bg-transparent text-foreground w-full px-3 outline-none text-sm"
            type="text"
          />
        </div>
      </div>
    </div>
  );
};
