import React from "react";
import { DashboardOpportunity } from "../dashboardTypes";
import { ProbabilityRing } from "./ProbabilityRing";

interface Props {
  opportunities: DashboardOpportunity[];
  onViewAll?: () => void;
  onAdd?: (id: string) => void;
  favoriteIds?: Set<string>;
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
}) => {
  return (
    <div className="lg:col-span-2 rounded-2xl bg-card-dark border border-white/5 overflow-hidden flex flex-col">
      <div className="p-6 border-b border-white/5 flex items-center justify-between">
        <h3 className="text-lg font-bold text-white">Top oportunidades del día</h3>
        <button
          type="button"
          onClick={onViewAll}
          className="text-sm text-primary hover:text-primary-hover font-medium flex items-center gap-1 transition-colors"
        >
          Ver todas <span className="material-symbols-outlined text-sm">arrow_forward</span>
        </button>
      </div>

      <div className="w-full">
        <div className="grid grid-cols-12 gap-2 bg-card-dark text-sm text-white font-bold px-6 py-4 border-b border-white/5">
          <div className="col-span-3">Partido / Liga</div>
          <div className="col-span-3">Pick / Cuota</div>
          <div className="col-span-1">Prob %</div>
          <div className="col-span-2 text-center">EV</div>
          <div className="col-span-2">Stake</div>
          <div className="col-span-1"></div>
        </div>

        <div className="divide-y divide-white/5 bg-background-dark/10">
          {opportunities.length === 0 ? (
            <div className="px-6 py-6 text-sm text-text-secondary">No hay oportunidades para mostrar.</div>
          ) : (
            opportunities.map((opp) => {
              const isFavorite = favoriteIds?.has(opp.id) ?? false;
              const icon = isFavorite ? "done" : "add";
              const title = isFavorite ? "Marcado" : "Agregar / marcar";

              return (
                <div
                  key={opp.id}
                  className="grid grid-cols-12 gap-2 px-6 py-5 hover:bg-white/5 transition-colors group items-center"
                >
                <div className="col-span-3">
                  <div className="flex flex-col">
                    <span className="font-bold text-white text-base">
                      {opp.homeTeam} vs. {opp.awayTeam}
                    </span>
                    <span className="text-xs text-text-secondary">
                      {opp.league}{opp.time ? ` • ${opp.time}` : ""}
                    </span>
                  </div>
                </div>

                <div className="col-span-3">
                  <div className="flex flex-col">
                    <span className="text-white font-medium truncate" title={opp.pick}>{opp.pick}</span>
                    <span className={`font-bold ${oddsClass(opp.color)}`}>@ {opp.odds.toFixed(2)}</span>
                  </div>
                </div>

                <div className="col-span-1">
                  <ProbabilityRing percent={opp.prob} color={opp.color} />
                </div>

                <div className="col-span-2 text-center">
                  <span className={`font-bold ${oddsClass(opp.color)}`}>{opp.ev >= 0 ? "+" : ""}{opp.ev.toFixed(2)}</span>
                </div>

                <div className="col-span-2">
                  <div className="flex flex-col">
                    <span className="text-white font-bold">${opp.stake.toFixed(2)}</span>
                    <span className="text-xs text-text-secondary">{opp.unitPercent.toFixed(2)}% banca</span>
                  </div>
                </div>

                <div className="col-span-1 text-right">
                  <button
                    type="button"
                    onClick={() => onAdd?.(opp.id)}
                    className={[
                      "h-8 w-8 rounded-full bg-white/10 flex items-center justify-center transition-all",
                      isFavorite
                        ? "text-primary bg-primary/20 hover:bg-primary hover:text-background-dark"
                        : `${opp.color === "primary" ? "text-primary" : "text-white"} hover:bg-primary hover:text-background-dark`,
                    ].join(" ")}
                    title={title}
                    aria-pressed={isFavorite}
                  >
                    <span className="material-symbols-outlined text-[18px]">{icon}</span>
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
