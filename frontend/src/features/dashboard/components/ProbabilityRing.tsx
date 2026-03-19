import React from "react";
import { AccentColor } from "../dashboardTypes";

interface ProbabilityRingProps {
  percent: number;
  color: AccentColor;
  size?: number;
}

export const ProbabilityRing: React.FC<ProbabilityRingProps> = ({
  percent,
  color,
  size = 40,
}) => {
  const radius = 15.9155;
  const circumference = radius * 2 * Math.PI;
  const offset = circumference - (percent / 100) * circumference;

  const colorClass: Record<AccentColor, string> = {
    primary: "text-primary",
    "accent-amber": "text-accent-amber",
    "accent-red": "text-accent-red",
    "success": "text-success",
  };

  return (
    <div style={{ height: size, width: size }} className="relative shrink-0">
      <svg className="h-full w-full -rotate-90" viewBox="0 0 36 36">
        <path
          className="text-muted"
          d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
          fill="none"
          stroke="currentColor"
          strokeWidth="4"
        />
        <path
          className={colorClass[color]}
          d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
          fill="none"
          stroke="currentColor"
          strokeDasharray={`${circumference}, ${circumference}`}
          strokeDashoffset={offset}
          strokeLinecap="round"
          strokeWidth="4"
        />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[10px] font-bold text-foreground">
        {Math.round(percent)}%
      </span>
    </div>
  );
};
