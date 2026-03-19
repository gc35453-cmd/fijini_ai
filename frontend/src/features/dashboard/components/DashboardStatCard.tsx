import React from "react";
import { DashboardStatMetric, AccentColor } from "../dashboardTypes";

const highlightText: Record<AccentColor, string> = {
  primary: "text-primary",
  "accent-amber": "text-accent-amber",
  "accent-red": "text-accent-red",
  "success": "text-success",
};

export const DashboardStatCard: React.FC<{ stat: DashboardStatMetric }> = ({ stat }) => {
  const valueClass = stat.highlightColor ? highlightText[stat.highlightColor] : "text-foreground";

  return (
    <div className="relative overflow-hidden rounded-2xl bg-card p-6 border border-border shadow-lg group hover:border-primary/30 transition-all duration-200 card-hover">
      <div className="flex flex-col gap-1 relative z-10">
        <span className="text-sm font-medium text-muted-foreground flex items-center gap-2">
          <span className="material-symbols-outlined text-[18px]">{stat.icon}</span>
          {stat.label}
        </span>

        <span className={`text-3xl font-bold tracking-tight ${valueClass}`}>{stat.value}</span>

        {stat.subValue && !stat.isPositive && (
          <span className="text-xs text-muted-foreground mt-2">{stat.subValue}</span>
        )}

        {stat.subValue && stat.isPositive && (
          <div className="mt-2 flex items-center gap-1 text-xs font-bold text-primary bg-primary/10 w-fit px-2 py-1 rounded-full">
            {stat.subIcon && (
              <span className="material-symbols-outlined text-[14px]">{stat.subIcon}</span>
            )}
            {stat.subValue}
          </div>
        )}

        {stat.progress !== undefined && (
          <div className="mt-2 w-full bg-muted rounded-full h-1.5">
            <div className="bg-primary h-1.5 rounded-full" style={{ width: `${Math.max(0, Math.min(100, stat.progress))}%` }} />
          </div>
        )}
      </div>
    </div>
  );
};
