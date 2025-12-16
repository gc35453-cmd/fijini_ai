import React from "react";
import { DashboardRecentItem } from "../dashboardTypes";

interface Props {
  results: DashboardRecentItem[];
  title?: string;
}

export const DashboardRecentResults: React.FC<Props> = ({ results, title = "Actividad reciente" }) => {
  return (
    <div className="rounded-2xl bg-card-dark border border-white/5 p-6 flex flex-col">
      <h3 className="text-lg font-bold text-white mb-4">{title}</h3>
      <div className="flex flex-col gap-4">
        {results.length === 0 ? (
          <p className="text-sm text-text-secondary">Sin actividad reciente.</p>
        ) : (
          results.map((result) => {
            const isWin = result.result === "win";
            const isLoss = result.result === "loss";
            const isPending = result.result === "pending";

            const colorClass = isWin
              ? "text-primary"
              : isLoss
                ? "text-accent-red"
                : "text-text-secondary";

            const barClass = isWin ? "bg-primary" : isLoss ? "bg-accent-red" : "bg-white/10";

            const amountText =
              result.amount == null
                ? "—"
                : `${isWin ? "+" : isLoss ? "-" : ""} $${result.amount}`;

            const icon = isWin ? "check_circle" : isLoss ? "cancel" : "hourglass_empty";

            return (
              <div key={result.id} className="flex items-center gap-3">
                <div className={`h-10 w-1 ${barClass} rounded-full`} />
                <div className="flex-1">
                  <div className="flex justify-between items-center mb-1 gap-3">
                    <span className="text-sm font-bold text-white truncate" title={result.match}>
                      {result.match}
                    </span>
                    <span className={`text-xs ${colorClass} font-bold whitespace-nowrap`}>{amountText}</span>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-text-secondary">
                    <span className="bg-white/10 px-1.5 py-0.5 rounded text-[10px] uppercase font-bold text-white/80">
                      {result.leagueShort}
                    </span>
                    <span className="truncate" title={result.prediction}>Predicción: {result.prediction}</span>
                    <span className={`material-symbols-outlined text-[14px] ${colorClass}`}>{icon}</span>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
