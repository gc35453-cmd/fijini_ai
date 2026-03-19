import React from "react";
import { DashboardOpportunity } from "../dashboardTypes";
import { ProbabilityRing } from "./ProbabilityRing";

interface Props {
  opportunities: DashboardOpportunity[];
  onViewAll?: () => void;
  onAdd?: (id: string) => void;
  favoriteIds?: Set<string>;
  onSelectForML?: (id: string) => void;
  selectedMLId?: string;
}

const oddsClass = (color: DashboardOpportunity["color"]) => {
  if (color === "primary") return "text-primary";
  if (color === "accent-amber") return "text-accent-amber";
  return "text-accent-red";
};

export const DashboardOpportunitiesTable: React.FC<Props> = ({
  opportunities,
  onViewAll,
  onAdd,
  favoriteIds,
  onSelectForML,
  selectedMLId,
}) => {
  return (
    <div className="glass-panel rounded-2xl overflow-hidden flex flex-col h-full border-white/5">
      <div className="p-6 border-b border-white/10 flex items-center justify-between bg-black/20">
        <div>
          <h3 className="text-lg font-bold text-white flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">auto_awesome</span>
            Top oportunidades del día
          </h3>
          <p className="text-xs text-white/50 mt-1">Estimaciones matemáticas de alto valor</p>
        </div>
        <button
          type="button"
          onClick={onViewAll}
          className="text-sm text-primary hover:text-primary-glow font-medium flex items-center gap-1 transition-colors bg-primary/10 px-4 py-2 rounded-lg"
        >
          Explorar todo <span className="material-symbols-outlined text-sm">arrow_forward</span>
        </button>
      </div>

      <div className="w-full flex-1 relative data-grid-bg">
        <div className="grid grid-cols-12 gap-2 text-[11px] uppercase tracking-wider text-white/40 font-bold px-6 py-4 border-b border-white/5">
          <div className="col-span-3">Partido / Liga</div>
          <div className="col-span-3">Pick / Cuota</div>
          <div className="col-span-2 text-center">Avenor</div>
          <div className="col-span-1 text-center">Edge</div>
          <div className="col-span-2">Kelly Stake</div>
          <div className="col-span-1"></div>
        </div>

        <div className="divide-y divide-white/5">
          {opportunities.length === 0 ? (
            <div className="px-6 py-12 text-center text-sm text-white/40 flex flex-col items-center">
              <span className="material-symbols-outlined text-4xl mb-3 opacity-20">hourglass_empty</span>
              No hay oportunidades para mostrar actualmente.
            </div>
          ) : (
            opportunities.map((opp) => {
              const isFavorite = favoriteIds?.has(opp.id) ?? false;
              const isSelectedCount = selectedMLId === opp.id;
              
              const icon = isFavorite ? "done" : "add";
              const title = isFavorite ? "Marcado" : "Agregar / marcar";

              return (
                <div
                  key={opp.id}
                  onClick={() => onSelectForML?.(opp.id)}
                  className={`grid grid-cols-12 gap-2 px-6 py-4 transition-all cursor-pointer group items-center relative
                    ${isSelectedCount ? 'bg-primary/10 border-l-2 border-l-primary' : 'hover:bg-white/5 border-l-2 border-l-transparent'}
                  `}
                >
                  {/* Subtle highlight row background on hover */}
                  <div className="absolute inset-0 bg-gradient-to-r from-white/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none" />
                  
                  <div className="col-span-3 relative z-10">
                    <div className="flex flex-col">
                      <span className="font-semibold text-white/90 text-sm truncate">
                        {opp.homeTeam} <span className="text-white/30 text-xs px-1">vs</span> {opp.awayTeam}
                      </span>
                      <span className="text-[11px] text-white/40 mt-0.5 font-medium tracking-wide">
                        {opp.league}{opp.time ? ` • ${opp.time}` : ""}
                      </span>
                    </div>
                  </div>

                  <div className="col-span-3 relative z-10">
                    <div className="flex flex-col">
                      <span className="text-white/80 font-medium text-sm truncate" title={opp.pick}>{opp.pick}</span>
                      <span className={`font-bold text-sm mt-0.5 ${oddsClass(opp.color)}`}>@ {opp.odds.toFixed(2)}</span>
                    </div>
                  </div>

                  <div className="col-span-2 flex items-center justify-center relative z-10">
                    <ProbabilityRing percent={opp.prob} color={opp.color} />
                  </div>

                  <div className="col-span-1 text-center relative z-10">
                    <span className={`font-bold text-sm bg-black/40 px-2 py-1 rounded border border-white/5 ${opp.ev >= 0 ? oddsClass(opp.color) : 'text-white/40'}`}>
                      {opp.ev >= 0 ? "+" : ""}{(opp.ev * 100).toFixed(1)}%
                    </span>
                  </div>

                  <div className="col-span-2 relative z-10">
                    <div className="flex flex-col">
                      <span className="text-white/90 font-bold text-sm">${opp.stake.toFixed(2)}</span>
                      <span className="text-[11px] text-white/40 mt-0.5">{opp.unitPercent.toFixed(2)}% banca</span>
                    </div>
                  </div>

                  <div className="col-span-1 flex justify-end relative z-10">
                    <button
                      type="button"
                      onClick={(e) => { e.stopPropagation(); onAdd?.(opp.id); }}
                      className={[
                        "h-8 w-8 rounded-full flex items-center justify-center transition-all bg-black/40 border border-white/10",
                        isFavorite
                          ? "text-primary border-primary/50 bg-primary/20 hover:bg-primary hover:text-black shadow-[0_0_10px_hsl(var(--primary)/0.3)]"
                          : `text-white/60 hover:text-white hover:border-white/30`,
                      ].join(" ")}
                      title={title}
                      aria-pressed={isFavorite}
                    >
                      <span className="material-symbols-outlined text-[16px]">{icon}</span>
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
};
