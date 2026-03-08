import React from "react";
import { DashboardCategoryCard } from "../dashboardTypes";

interface Props {
  category: DashboardCategoryCard;
  onClick?: (type: DashboardCategoryCard["type"]) => void;
}

export const DashboardActionCard: React.FC<Props> = ({ category, onClick }) => {
  const colors = {
    pro: {
      bg: "hover:shadow-[0_0_20px_rgba(40,182,132,0.10)] hover:border-primary/30",
      iconBg: "bg-primary/20 text-primary group-hover:bg-primary group-hover:text-primary-foreground",
      badge: "bg-primary text-primary-foreground",
    },
    valor: {
      bg: "hover:shadow-[0_0_20px_rgba(251,191,36,0.10)] hover:border-accent-amber/30",
      iconBg: "bg-accent-amber/20 text-accent-amber group-hover:bg-accent-amber group-hover:text-primary-foreground",
      badge: "bg-accent-amber/20 text-accent-amber border border-accent-amber/20",
    },
    sonadoras: {
      bg: "hover:shadow-[0_0_20px_rgba(248,113,113,0.10)] hover:border-accent-red/30",
      iconBg: "bg-accent-red/20 text-accent-red group-hover:bg-accent-red group-hover:text-primary-foreground",
      badge: "bg-accent-red/20 text-accent-red border border-accent-red/20",
    },
  } as const;

  const style = colors[category.type];

  return (
    <button
      type="button"
      onClick={() => onClick?.(category.type)}
      className={`text-left rounded-2xl bg-card p-5 border border-border transition-all duration-200 cursor-pointer group card-hover hover:scale-[1.01] active:scale-[0.98] ${style.bg}`}
    >
      <div className="flex justify-between items-start mb-4">
        <div className={`h-10 w-10 rounded-full flex items-center justify-center transition-colors ${style.iconBg}`}>
          <span className="material-symbols-outlined">{category.icon}</span>
        </div>
        <span className={`text-xs font-bold px-2 py-1 rounded-full ${style.badge}`}>{category.tag}</span>
      </div>

      <h3 className="text-muted-foreground text-sm font-medium">{category.title}</h3>
      <div className="flex items-end gap-2 mt-1">
        <span className="text-2xl font-bold text-foreground">{category.count}</span>
        <span className="text-sm text-muted-foreground mb-1">{category.subtitle}</span>
      </div>
    </button>
  );
};
