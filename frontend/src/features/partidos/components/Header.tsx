import React from "react";
import { RefreshCcw } from "lucide-react";

interface HeaderProps {
  title?: string;
  subtitle?: string;
  onRefresh: () => void;
  isRefreshing?: boolean;
  rightSlot?: React.ReactNode;
}

export const Header: React.FC<HeaderProps> = ({
  title = "Lista de Partidos",
  subtitle = "Partidos almacenados en la base, con filtros por fecha y estado.",
  onRefresh,
  isRefreshing = false,
  rightSlot,
}) => {
  return (
    <header className="flex flex-col gap-4 border-b border-border bg-background/60 px-6 py-5">
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-foreground tracking-tight">{title}</h1>
          <p className="text-xs text-muted-foreground mt-1">{subtitle}</p>
        </div>

        <div className="flex items-center gap-3">
          {rightSlot}
          <button
            type="button"
            onClick={onRefresh}
            disabled={isRefreshing}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-primary hover:bg-primary/85 text-primary-foreground text-sm font-bold transition-colors disabled:opacity-70"
          >
            <RefreshCcw size={16} />
            {isRefreshing ? "Actualizando..." : "Refrescar"}
          </button>
        </div>
      </div>
    </header>
  );
};
