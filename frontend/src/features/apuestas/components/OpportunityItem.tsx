import React, { useEffect, useRef, useState } from "react";
import { Star, ArrowUpRight, Copy } from "lucide-react";
import type { OpportunityVM } from "../viewModels";
import { useSettings } from "../../../hooks/useSettings";
import { formatOdds } from "../../../lib/formatOdds";

interface OpportunityItemProps {
  opportunity: OpportunityVM;
  isSelected: boolean;
  onSelect: () => void;
  isFavorite?: boolean;
  onToggleFavorite?: (opportunity: OpportunityVM) => void;
}

function typeBadgeClass(type: OpportunityVM["type"]) {
  switch (type) {
    case "PRO":
      return "bg-primary/20 text-primary border-primary/20";
    case "VALUE":
      return "bg-accent-amber/20 text-accent-amber border-accent-amber/20";
    case "DREAMER":
      return "bg-accent-magenta/20 text-accent-magenta border-accent-magenta/20";
    default:
      return "bg-[#151a2d] text-text-muted border-[#262e54]";
  }
}

function typeDotClass(type: OpportunityVM["type"]) {
  switch (type) {
    case "PRO":
      return "bg-primary";
    case "VALUE":
      return "bg-accent-amber";
    case "DREAMER":
      return "bg-accent-magenta";
    default:
      return "bg-text-muted";
  }
}

function typeTextClass(type: OpportunityVM["type"]) {
  switch (type) {
    case "PRO":
      return "text-primary";
    case "VALUE":
      return "text-accent-amber";
    case "DREAMER":
      return "text-accent-magenta";
    default:
      return "text-text-muted";
  }
}

function TeamAvatar({ name, initials, logo }: { name: string; initials: string; logo?: string }) {
  if (logo) {
    return (
      <img
        src={logo}
        alt={name}
        className="w-10 h-10 rounded-full bg-white/10 p-1"
        loading="lazy"
      />
    );
  }
  return (
    <div className="w-10 h-10 rounded-full bg-[#0f1430] border border-[#262e54] flex items-center justify-center text-white font-bold text-sm">
      {initials}
    </div>
  );
}

export const OpportunityItem: React.FC<OpportunityItemProps> = ({
  opportunity,
  isSelected,
  onSelect,
  isFavorite = false,
  onToggleFavorite,
}) => {
  const [settings] = useSettings();
  const badge = typeBadgeClass(opportunity.type);
  const dot = typeDotClass(opportunity.type);
  const typeText = typeTextClass(opportunity.type);
  const [copyFeedback, setCopyFeedback] = useState<string | null>(null);
  const copyTimeoutRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimeoutRef.current) {
        window.clearTimeout(copyTimeoutRef.current);
      }
    };
  }, []);

  const showCopyFeedback = (message: string) => {
    setCopyFeedback(message);
    if (copyTimeoutRef.current) {
      window.clearTimeout(copyTimeoutRef.current);
    }
    copyTimeoutRef.current = window.setTimeout(() => {
      setCopyFeedback(null);
    }, 2000);
  };

  const copyDetails = async () => {
    const text = [
      `Partido: ${opportunity.homeTeam.name} vs ${opportunity.awayTeam.name}`,
      `Liga: ${opportunity.league}`,
      `Pick: ${opportunity.pick}`,
      `Cuota: ${opportunity.odds.toFixed(2)}`,
      `AI Prob: ${opportunity.aiProb}%`,
      `EV: ${opportunity.ev}%`,
    ].join("\n");

    try {
      if (!navigator?.clipboard?.writeText) {
        throw new Error("Clipboard API no disponible");
      }
      await navigator.clipboard.writeText(text);
      showCopyFeedback("Copiado");
    } catch {
      showCopyFeedback("No se pudo copiar");
    }
  };

  return (
    <div
      className={`p-4 rounded-2xl border transition-all duration-200 cursor-pointer group relative overflow-hidden ${
        isSelected
          ? "bg-panel-highlight border-primary shadow-lg shadow-primary/10"
          : "bg-panel-dark border-[#1e2538] hover:border-[#36406f]"
      }`}
      onClick={onSelect}
    >
      {opportunity.type === "PRO" && (
        <div className="absolute inset-0 bg-gradient-to-r from-primary/5 to-transparent opacity-70" />
      )}

      <div className="relative z-10">
        <div className="flex justify-between items-start">
          <div className="flex gap-3">
            <div className="flex -space-x-3">
              <TeamAvatar {...opportunity.homeTeam} />
              <TeamAvatar {...opportunity.awayTeam} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-mono text-text-muted">
                  {opportunity.time}
                </span>
                <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-[#151a2d] text-text-muted border border-[#262e54]">
                  {opportunity.league}
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${badge}`}
                >
                  {opportunity.type === "PRO"
                    ? "PRO"
                    : opportunity.type === "VALUE"
                      ? "VALUE"
                      : "DREAMER"}
                </span>
              </div>
              <div className="flex items-center gap-2 mt-1">
                <span
                  className={`text-sm font-bold ${
                    isSelected ? "text-white" : "text-text-main"
                  }`}
                >
                  {opportunity.homeTeam.name}
                </span>
                <span className="text-text-muted text-xs">vs</span>
                <span
                  className={`text-sm font-bold ${
                    isSelected ? "text-white" : "text-text-main"
                  }`}
                >
                  {opportunity.awayTeam.name}
                </span>
              </div>
              <div className="flex items-center gap-2 mt-1">
                <span className="text-sm font-medium text-text-muted">
                  {opportunity.raw.mercado}
                </span>
                <ArrowUpRight size={14} className={typeText} />
              </div>
            </div>
          </div>

          <div className="text-right">
            <div className="flex items-center justify-end gap-1">
              <span className={`w-2 h-2 rounded-full ${dot}`} />
              <span className={`text-xs font-bold ${typeText}`}>AI</span>
            </div>
            <div className="mt-1 flex flex-col items-end">
              <span className="text-[10px] uppercase text-text-muted font-bold tracking-wider">
                Pick
              </span>
              <span
                className={`text-sm font-bold ${
                  isSelected ? "text-white" : "text-text-main"
                }`}
              >
                {opportunity.pick}
              </span>
              <span className="text-xs text-text-muted">
                Odds:{" "}
                <span className="text-white font-mono">
                  {formatOdds(opportunity.odds, settings.oddsFormat)}
                </span>
              </span>
            </div>
          </div>
        </div>

        <div className="mt-3 flex justify-between items-end">
          <div className="flex items-center gap-4">
            <div className="text-center">
              <span className="text-[10px] text-text-muted">AI Prob</span>
              <div className="w-14 h-1 bg-[#070a13] rounded-full mt-1 overflow-hidden">
                <div
                  className="h-full bg-primary rounded-full"
                  style={{ width: `${opportunity.aiProb}%` }}
                />
              </div>
              <span className="text-xs font-bold text-white font-mono">
                {opportunity.aiProb}%
              </span>
            </div>
            <div className="text-center">
              <span className="text-[10px] uppercase text-text-muted font-bold">EV</span>
              <span className={`block text-base font-bold font-mono ${typeText}`}>
                +{opportunity.ev}%
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 opacity-0 group-hover:opacity-100 transition-opacity">
            <button
              type="button"
              className={`p-2 rounded-lg bg-[#070a13] transition-colors ${
                isFavorite ? "text-primary" : "text-text-muted hover:text-white"
              }`}
              title="Star"
              onClick={(e) => {
                e.stopPropagation();
                onToggleFavorite?.(opportunity);
              }}
            >
              <Star size={18} fill={isFavorite ? "currentColor" : "none"} />
            </button>
            <button
              type="button"
              className="p-2 rounded-lg bg-[#151a2d] text-text-muted hover:text-white hover:bg-[#36406f] transition-colors"
              title="Copy Details"
              onClick={(e) => {
                e.stopPropagation();
                void copyDetails();
              }}
            >
              <Copy size={18} />
            </button>
            {copyFeedback ? (
              <span className="text-[10px] text-text-muted" role="status" aria-live="polite">
                {copyFeedback}
              </span>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
};
