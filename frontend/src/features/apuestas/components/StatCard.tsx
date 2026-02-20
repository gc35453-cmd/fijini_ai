import React from "react";
import { Database, BadgeCheck, Star, Rocket, TrendingUp } from "lucide-react";

export interface StatVM {
  label: string;
  value: string;
  trend?: string;
  trendLabel?: string;
  iconName: "dataset" | "verified" | "stars" | "rocket";
  colorClass: string;
}

interface StatCardProps {
  stat: StatVM;
}

export const StatCard: React.FC<StatCardProps> = ({ stat }) => {
  const getIcon = (name: StatVM["iconName"]) => {
    switch (name) {
      case "dataset":
        return <Database className={`w-5 h-5 ${stat.colorClass}`} />;
      case "verified":
        return <BadgeCheck className={`w-5 h-5 ${stat.colorClass}`} />;
      case "stars":
        return <Star className={`w-5 h-5 ${stat.colorClass}`} />;
      case "rocket":
        return <Rocket className={`w-5 h-5 ${stat.colorClass}`} />;
      default:
        return null;
    }
  };

  const getBgIcon = (name: StatVM["iconName"]) => {
    switch (name) {
      case "dataset":
        return <Database size={80} />;
      case "verified":
        return <BadgeCheck size={80} />;
      case "stars":
        return <Star size={80} />;
      case "rocket":
        return <Rocket size={80} />;
      default:
        return null;
    }
  };

  const isPro = stat.label === "Pro Bets";
  const isValue = stat.label === "Value Bets";
  const isDreamer = stat.label === "Dreamer Bets";

  let borderColor = "border-border";
  let hoverBorder = "hover:border-muted-foreground/50";

  if (isPro) {
    borderColor = "border-primary/30";
    hoverBorder = "";
  } else if (isValue) {
    hoverBorder = "hover:border-accent-amber/50";
  } else if (isDreamer) {
    hoverBorder = "hover:border-accent-magenta/50";
  }

  return (
    <div
      className={`bg-muted border ${borderColor} p-5 rounded-2xl flex flex-col gap-2 relative overflow-hidden group ${hoverBorder} transition-colors`}
    >
      {isPro && (
        <div className="absolute inset-0 bg-gradient-to-r from-primary/5 to-transparent" />
      )}

      <div className="flex justify-between items-start z-10">
        <span
          className={`${stat.colorClass.replace(
            "text-",
            "text-opacity-80 ",
          )} text-sm font-bold flex items-center gap-1`}
        >
          {isPro && (
            <span className="size-2 rounded-full bg-primary animate-pulse mr-1" />
          )}
          {stat.label}
        </span>
        <span className="opacity-50">{getIcon(stat.iconName)}</span>
      </div>

      <div className="flex items-end gap-3 z-10">
        <span className="text-3xl font-bold text-foreground">{stat.value}</span>
        {stat.trend && (
          <span className="text-xs font-medium text-primary bg-primary/10 px-1.5 py-0.5 rounded flex items-center">
            <TrendingUp size={14} className="mr-0.5" /> {stat.trend}
          </span>
        )}
        {stat.trendLabel && (
          <span
            className={`text-xs font-medium flex items-center ${
              stat.trendLabel.includes("+")
                ? "text-primary"
                : stat.trendLabel.includes("-")
                  ? "text-destructive"
                  : "text-muted-foreground"
            }`}
          >
            {stat.trendLabel}
          </span>
        )}
      </div>

      {/* Decorative BG Icon */}
      {stat.label === "Total Opportunities" && (
        <div className="absolute right-[-10px] bottom-[-10px] opacity-5 group-hover:opacity-10 transition-opacity rotate-12">
          {getBgIcon(stat.iconName)}
        </div>
      )}
    </div>
  );
};
