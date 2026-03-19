import React, { useEffect, useRef, useState } from "react";
import {
  Share2,
  X,
  TrendingDown,
  Wallet,
  Star,
  BarChart3,
} from "lucide-react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import type { OpportunityVM } from "../viewModels";
import { useSettings } from "../../../hooks/useSettings";
import { formatOdds } from "../../../lib/formatOdds";

interface DetailPanelProps {
  opportunity: OpportunityVM;
  onClose: () => void;
  onRegisterBet: (opportunity: OpportunityVM) => void;
  onToggleFavorite?: (opportunity: OpportunityVM) => void;
  isFavorite?: boolean;
  isMobile?: boolean;
}

export const DetailPanel: React.FC<DetailPanelProps> = ({
  opportunity,
  onClose,
  onRegisterBet,
  onToggleFavorite,
  isFavorite = false,
  isMobile = false,
}) => {
  const [settings] = useSettings();
  const [shareFeedback, setShareFeedback] = useState<string | null>(null);
  const shareTimeoutRef = useRef<number | null>(null);
  const typeColor =
    opportunity.type === "PRO"
      ? "text-primary"
      : opportunity.type === "VALUE"
        ? "text-ring"
        : "text-accent-amber";

  useEffect(() => {
    return () => {
      if (shareTimeoutRef.current) {
        window.clearTimeout(shareTimeoutRef.current);
      }
    };
  }, []);

  const showShareFeedback = (message: string) => {
    setShareFeedback(message);
    if (shareTimeoutRef.current) {
      window.clearTimeout(shareTimeoutRef.current);
    }
    shareTimeoutRef.current = window.setTimeout(() => {
      setShareFeedback(null);
    }, 2000);
  };

  const handleShare = async () => {
    const url = window.location.href;
    const title = `Avenor.ai - ${opportunity.homeTeam.name} vs ${opportunity.awayTeam.name}`;
    const text = `${opportunity.pick} (${opportunity.league})`;

    const tryClipboard = async () => {
      if (!navigator?.clipboard?.writeText) return false;
      await navigator.clipboard.writeText(url);
      showShareFeedback("Link copiado");
      return true;
    };

    if (navigator.share) {
      try {
        await navigator.share({ title, text, url });
        showShareFeedback("Compartido");
        return;
      } catch (error: any) {
        if (error?.name === "AbortError") return;
      }
    }

    try {
      const copied = await tryClipboard();
      if (copied) return;
    } catch {
      // fall through to alert
    }

    alert("No se pudo compartir el enlace.");
  };

  return (
    <div
      className={
        isMobile
          ? "bg-secondary border border-primary rounded-2xl p-4"
          : "bg-secondary border-l border-border p-6 h-full overflow-auto"
      }
    >
      <div className="flex justify-between items-start mb-6">
        <div>
          <h2 className="text-xl font-bold text-foreground flex items-center gap-2">
            {opportunity.homeTeam.name} <span className="text-muted-foreground">vs</span> {opportunity.awayTeam.name}
          </h2>
          <div className="flex items-center gap-2 mt-1">
            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-muted text-muted-foreground border border-border">
              {opportunity.league}
            </span>
            <span className={`text-xs font-bold ${typeColor}`}>{opportunity.type}</span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="p-1 text-muted-foreground hover:text-foreground"
            title="Compartir"
            onClick={handleShare}
          >
            <Share2 size={20} />
          </button>
          {shareFeedback ? (
            <span className="text-[10px] text-muted-foreground" role="status" aria-live="polite">
              {shareFeedback}
            </span>
          ) : null}
          <button type="button" className="p-1 text-muted-foreground hover:text-foreground" onClick={onClose} title="Cerrar">
            <X size={20} />
          </button>
        </div>
      </div>

      <div className="bg-muted border border-border rounded-2xl p-4 mb-6">
        <div className="flex justify-between items-center">
          <div>
            <span className="text-xs text-muted-foreground uppercase">Pick</span>
            <h3 className="text-lg font-bold text-foreground mt-1">{opportunity.pick}</h3>
            <p className="text-[10px] text-muted-foreground mt-1">
              Implied: {opportunity.impliedProbability}%
            </p>
          </div>
          <div className="text-right">
            <span className="text-xs text-muted-foreground uppercase">Odds</span>
            <p className="text-2xl font-mono font-bold text-foreground mt-1">
              {formatOdds(opportunity.odds, settings.oddsFormat)}
            </p>
            <p className={`text-sm font-bold ${typeColor}`}>AI Edge</p>
          </div>
        </div>
      </div>

      <div className="bg-muted border border-border rounded-2xl p-4 mb-6">
        <h4 className="text-xs font-bold text-foreground uppercase tracking-wider mb-2">
          Rationale (motor)
        </h4>
        <p className="text-sm text-muted-foreground leading-relaxed whitespace-pre-line">
          {opportunity.reasoning}
        </p>
        <div className="mt-4 flex justify-between items-center">
          <div className="flex items-center gap-2">
            <BarChart3 size={18} className="text-primary" />
            <span className="text-muted-foreground">Model Confidence</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-32 h-2 bg-background rounded-full overflow-hidden">
              <div
                className="h-full bg-primary rounded-full"
                style={{ width: `${opportunity.confidence}%` }}
              />
            </div>
            <span className="text-sm font-mono font-bold text-foreground">
              {opportunity.confidence}%
            </span>
          </div>
        </div>

        <div className="mt-4 flex justify-between items-center">
          <div className="flex items-center gap-2">
            <TrendingDown size={18} className={typeColor} />
            <span className="text-muted-foreground">Value Edge (EV)</span>
          </div>
          <span className={`text-sm font-mono font-bold ${typeColor}`}>
            +{opportunity.ev}%
          </span>
        </div>
      </div>

      <div className="bg-muted border border-border rounded-2xl p-4 mb-6">
        <h4 className="text-xs font-bold text-foreground uppercase tracking-wider mb-3">
          Odds Movement
        </h4>
        <div className="h-40">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={opportunity.chartData}>
              <XAxis dataKey="time" hide />
              <YAxis hide domain={["dataMin", "dataMax"]} />
              <Tooltip
                contentStyle={{
                  background: "hsl(var(--popover))",
                  border: "1px solid hsl(var(--border))",
                  borderRadius: 8,
                  color: "hsl(var(--popover-foreground))",
                  fontSize: 12,
                }}
              />
              <Line type="monotone" dataKey="value" stroke="hsl(var(--primary))" strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className="flex justify-between text-xs text-muted-foreground mt-2">
          <span>
            Open: {formatOdds(opportunity.openingOdds, settings.oddsFormat)}
          </span>
          <span>
            Current: {formatOdds(opportunity.odds, settings.oddsFormat)}
          </span>
        </div>
      </div>

      <div className="bg-muted border border-border rounded-2xl p-4">
        <div className="flex items-center gap-2 mb-4">
          <Wallet size={18} className="text-accent-amber" />
          <h4 className="text-xs font-bold text-foreground uppercase tracking-wider">
            Stake Recommendation
          </h4>
        </div>

        <div className="flex justify-between mb-2">
          <div>
            <span className="block text-xs text-muted-foreground mb-1">Kelly Stake</span>
            <span className="text-lg font-bold text-foreground">
              {opportunity.stakePercent}%
            </span>
          </div>
          <div className="text-right">
            <span className="block text-xs text-muted-foreground mb-1">Amount</span>
            <span className="text-lg font-bold text-foreground">
              ${opportunity.stakeAmount}
            </span>
          </div>
        </div>

<div className="flex gap-2 mt-4">
  <button
    type="button"
    className="flex-1 py-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-bold transition-colors"
    onClick={() => onRegisterBet(opportunity)}
  >
    Register Bet
  </button>

  <button
    type="button"
    className={`p-2 rounded-lg bg-muted hover:bg-accent border border-border transition-colors ${
      isFavorite ? "text-primary" : "text-muted-foreground hover:text-foreground"
    }`}
    title="Favorite"
    onClick={() => onToggleFavorite?.(opportunity)}
  >
    <Star size={18} fill={isFavorite ? "currentColor" : "none"} />
  </button>
</div>

        <div className="mt-4 text-xs text-muted-foreground">
          Stake basado en un bankroll configurable. Si el bankroll es 0, se muestra $0.
        </div>
      </div>
    </div>
  );
};
