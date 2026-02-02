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
      ? "text-emerald-400"
      : opportunity.type === "VALUE"
        ? "text-sky-400"
        : "text-amber-400";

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
    const title = `Fijini.ai - ${opportunity.homeTeam.name} vs ${opportunity.awayTeam.name}`;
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
          ? "bg-panel-highlight border border-primary rounded-2xl p-4"
          : "bg-panel-highlight border-l border-[#1e2538] p-6 h-full overflow-auto"
      }
    >
      <div className="flex justify-between items-start mb-6">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            {opportunity.homeTeam.name} <span className="text-text-muted">vs</span> {opportunity.awayTeam.name}
          </h2>
          <div className="flex items-center gap-2 mt-1">
            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-[#151a2d] text-text-muted border border-[#262e54]">
              {opportunity.league}
            </span>
            <span className={`text-xs font-bold ${typeColor}`}>{opportunity.type}</span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="p-1 text-text-muted hover:text-white"
            title="Compartir"
            onClick={handleShare}
          >
            <Share2 size={20} />
          </button>
          {shareFeedback ? (
            <span className="text-[10px] text-text-muted" role="status" aria-live="polite">
              {shareFeedback}
            </span>
          ) : null}
          <button type="button" className="p-1 text-text-muted hover:text-white" onClick={onClose} title="Cerrar">
            <X size={20} />
          </button>
        </div>
      </div>

      <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4 mb-6">
        <div className="flex justify-between items-center">
          <div>
            <span className="text-xs text-text-muted uppercase">Pick</span>
            <h3 className="text-lg font-bold text-white mt-1">{opportunity.pick}</h3>
            <p className="text-[10px] text-text-muted mt-1">
              Implied: {opportunity.impliedProbability}%
            </p>
          </div>
          <div className="text-right">
            <span className="text-xs text-text-muted uppercase">Odds</span>
            <p className="text-2xl font-mono font-bold text-white mt-1">
              {formatOdds(opportunity.odds, settings.oddsFormat)}
            </p>
            <p className={`text-sm font-bold ${typeColor}`}>AI Edge</p>
          </div>
        </div>
      </div>

      <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4 mb-6">
        <h4 className="text-xs font-bold text-white uppercase tracking-wider mb-2">
          Rationale (motor)
        </h4>
        <p className="text-sm text-text-muted leading-relaxed whitespace-pre-line">
          {opportunity.reasoning}
        </p>
        <div className="mt-4 flex justify-between items-center">
          <div className="flex items-center gap-2">
            <BarChart3 size={18} className="text-primary" />
            <span className="text-text-muted">Model Confidence</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-32 h-2 bg-[#070a13] rounded-full overflow-hidden">
              <div
                className="h-full bg-primary rounded-full"
                style={{ width: `${opportunity.confidence}%` }}
              />
            </div>
            <span className="text-sm font-mono font-bold text-white">
              {opportunity.confidence}%
            </span>
          </div>
        </div>

        <div className="mt-4 flex justify-between items-center">
          <div className="flex items-center gap-2">
            <TrendingDown size={18} className={typeColor} />
            <span className="text-text-muted">Value Edge (EV)</span>
          </div>
          <span className={`text-sm font-mono font-bold ${typeColor}`}>
            +{opportunity.ev}%
          </span>
        </div>
      </div>

      <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4 mb-6">
        <h4 className="text-xs font-bold text-white uppercase tracking-wider mb-3">
          Odds Movement
        </h4>
        <div className="h-40">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={opportunity.chartData}>
              <XAxis dataKey="time" hide />
              <YAxis hide domain={["dataMin", "dataMax"]} />
              <Tooltip
                contentStyle={{
                  background: "#070a13",
                  border: "1px solid #262e54",
                  borderRadius: 8,
                  color: "#e6e9f2",
                  fontSize: 12,
                }}
              />
              <Line type="monotone" dataKey="value" stroke="#28b684" strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className="flex justify-between text-xs text-text-muted mt-2">
          <span>
            Open: {formatOdds(opportunity.openingOdds, settings.oddsFormat)}
          </span>
          <span>
            Current: {formatOdds(opportunity.odds, settings.oddsFormat)}
          </span>
        </div>
      </div>

      <div className="bg-panel-dark border border-[#262e54] rounded-2xl p-4">
        <div className="flex items-center gap-2 mb-4">
          <Wallet size={18} className="text-accent-amber" />
          <h4 className="text-xs font-bold text-white uppercase tracking-wider">
            Stake Recommendation
          </h4>
        </div>

        <div className="flex justify-between mb-2">
          <div>
            <span className="block text-xs text-text-muted mb-1">Kelly Stake</span>
            <span className="text-lg font-bold text-white">
              {opportunity.stakePercent}%
            </span>
          </div>
          <div className="text-right">
            <span className="block text-xs text-text-muted mb-1">Amount</span>
            <span className="text-lg font-bold text-white">
              ${opportunity.stakeAmount}
            </span>
          </div>
        </div>

<div className="flex gap-2 mt-4">
  <button
    type="button"
    className="flex-1 py-2 rounded-lg bg-primary hover:bg-primary-hover text-black text-xs font-bold transition-colors"
    onClick={() => onRegisterBet(opportunity)}
  >
    Register Bet
  </button>

  <button
    type="button"
    className={`p-2 rounded-lg bg-[#151a2d] hover:bg-[#36406f] border border-[#262e54] transition-colors ${
      isFavorite ? "text-primary" : "text-text-muted hover:text-white"
    }`}
    title="Favorite"
    onClick={() => onToggleFavorite?.(opportunity)}
  >
    <Star size={18} fill={isFavorite ? "currentColor" : "none"} />
  </button>
</div>

        <div className="mt-4 text-xs text-text-muted">
          Stake basado en un bankroll configurable. Si el bankroll es 0, se muestra $0.
        </div>
      </div>
    </div>
  );
};
