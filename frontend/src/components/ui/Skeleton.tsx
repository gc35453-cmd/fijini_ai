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
