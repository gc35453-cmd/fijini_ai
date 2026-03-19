import React from "react";

export const Skeleton: React.FC<{ className?: string }> = ({ className }) => (
  <div className={`skeleton ${className ?? "h-4 w-full"}`} />
);

export const SkeletonCard: React.FC = () => (
  <div className="bg-card rounded-xl border border-border p-5 space-y-3">
    <Skeleton className="h-5 w-3/4" />
    <Skeleton className="h-4 w-1/2" />
    <div className="grid grid-cols-4 gap-3">
      <Skeleton className="h-16 rounded-lg" />
      <Skeleton className="h-16 rounded-lg" />
      <Skeleton className="h-16 rounded-lg" />
      <Skeleton className="h-16 rounded-lg" />
    </div>
  </div>
);

/** Skeleton rows for data tables — used by Picks and Performance pages */
export const SkeletonTableRows: React.FC<{ rows?: number; cols?: number }> = ({
  rows = 5,
  cols = 6,
}) => (
  <>
    {Array.from({ length: rows }).map((_, r) => (
      <tr key={r} className="border-b border-border/10">
        {Array.from({ length: cols }).map((_, c) => (
          <td key={c} className="py-3 pr-3">
            <Skeleton className={`h-3 rounded ${c === 0 ? "w-[70%]" : "w-[50%]"}`} />
          </td>
        ))}
      </tr>
    ))}
  </>
);

/** Metric cards skeleton for dashboard views */
export const SkeletonMetricCards: React.FC<{ count?: number }> = ({ count = 4 }) => (
  <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {Array.from({ length: count }).map((_, i) => (
      <div key={i} className="glass-panel rounded-2xl p-5 space-y-3">
        <Skeleton className="h-2.5 w-16" />
        <Skeleton className="h-7 w-24" />
        <Skeleton className="h-2 w-20" />
      </div>
    ))}
  </div>
);
