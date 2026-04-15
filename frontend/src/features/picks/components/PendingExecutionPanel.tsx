import React, { useCallback, useEffect, useState } from "react";
import { Check, X, Clock, AlertTriangle, Loader2 } from "lucide-react";
import {
  papertradePendingBets,
  papertradeConfirmBet,
  papertradeSkipBet,
  type PendingBet,
} from "../../../api/papertrade";

const MARKET_NAMES: Record<number, string> = {
  1: "1X2",
  5: "O/U",
  8: "BTTS",
  10: "DC",
  31: "AH",
  45: "Corners",
  80: "Cards",
};

function OddsFreshness({ ageHours, stale }: { ageHours: number | null; stale: boolean }) {
  if (ageHours == null) return <span className="text-muted-foreground/30">—</span>;
  const color = stale
    ? "text-red-400"
    : ageHours >= 1
      ? "text-amber-400"
      : "text-emerald-400";
  return (
    <span className={`inline-flex items-center gap-1 ${color}`} title={
      stale
        ? "Odds desactualizadas — verificar en la casa de apuestas antes de confirmar"
        : `Odds capturadas hace ${ageHours.toFixed(1)}h`
    }>
      <Clock className="h-3 w-3" />
      <span className="font-mono text-[10px]">{ageHours.toFixed(1)}h</span>
    </span>
  );
}

export const PendingExecutionPanel: React.FC = () => {
  const [bets, setBets] = useState<PendingBet[]>([]);
  const [loading, setLoading] = useState(true);
  const [confirmingId, setConfirmingId] = useState<number | null>(null);
  const [confirmOdds, setConfirmOdds] = useState<string>("");
  const [actionLoading, setActionLoading] = useState<number | null>(null);

  const fetchBets = useCallback(() => {
    setLoading(true);
    papertradePendingBets()
      .then(setBets)
      .catch(() => setBets([]))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    fetchBets();
  }, [fetchBets]);

  const handleConfirm = async (betId: number) => {
    const odds = parseFloat(confirmOdds);
    if (isNaN(odds) || odds <= 1) return;
    setActionLoading(betId);
    try {
      await papertradeConfirmBet(betId, odds);
      setConfirmingId(null);
      setConfirmOdds("");
      fetchBets();
    } catch {
      // Error handled silently
    } finally {
      setActionLoading(null);
    }
  };

  const handleSkip = async (betId: number) => {
    setActionLoading(betId);
    try {
      await papertradeSkipBet(betId);
      fetchBets();
    } catch {
      // Error handled silently
    } finally {
      setActionLoading(null);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-8">
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground/30" />
      </div>
    );
  }

  if (bets.length === 0) {
    return (
      <div className="panel-base rounded-[24px] p-6 text-center">
        <Check className="mx-auto mb-2 h-5 w-5 text-emerald-400/40" />
        <p className="text-sm text-muted-foreground/50">
          No hay apuestas pendientes de ejecucion
        </p>
      </div>
    );
  }

  return (
    <div className="panel-base rounded-[24px] p-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
          Pendientes de ejecucion
        </h3>
        <span className="rounded-full bg-amber-500/10 px-2.5 py-0.5 text-[10px] font-semibold text-amber-400">
          {bets.length}
        </span>
      </div>

      <div className="space-y-2">
        {bets.map((bet) => (
          <div
            key={bet.id}
            className="rounded-xl border border-border/10 bg-white/[0.02] p-3 transition-colors hover:bg-white/[0.04]"
          >
            <div className="flex items-center justify-between gap-3">
              {/* Match + selection */}
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="rounded bg-white/5 px-1.5 py-0.5 text-[9px] font-semibold uppercase text-muted-foreground/60">
                    {MARKET_NAMES[bet.market_id] ?? `M${bet.market_id}`}
                  </span>
                  <span className="truncate text-xs font-medium text-foreground/80">
                    {bet.home_team ?? "?"} vs {bet.away_team ?? "?"}
                  </span>
                </div>
                <div className="mt-1 flex items-center gap-3 text-[10px] text-muted-foreground/50">
                  <span className="font-mono font-semibold text-foreground/70">{bet.selection}</span>
                  <span>@ <span className="font-mono text-cyan-400">{bet.odd_exec.toFixed(2)}</span></span>
                  {bet.stake_eur != null && (
                    <span>€{bet.stake_eur.toFixed(2)}</span>
                  )}
                  <OddsFreshness ageHours={bet.odds_age_hours} stale={bet.odds_stale} />
                </div>
              </div>

              {/* Actions */}
              <div className="flex items-center gap-1.5">
                {confirmingId === bet.id ? (
                  <div className="flex items-center gap-1.5">
                    <input
                      type="number"
                      step="0.01"
                      min="1.01"
                      placeholder="Odds"
                      value={confirmOdds}
                      onChange={(e) => setConfirmOdds(e.target.value)}
                      className="w-16 rounded border border-border/20 bg-white/5 px-2 py-1 font-mono text-[11px] text-foreground outline-none focus:border-emerald-500/40"
                      autoFocus
                    />
                    <button
                      onClick={() => handleConfirm(bet.id)}
                      disabled={actionLoading === bet.id}
                      className="rounded-lg bg-emerald-500/15 p-1.5 text-emerald-400 transition-colors hover:bg-emerald-500/25 disabled:opacity-50"
                    >
                      <Check className="h-3 w-3" />
                    </button>
                    <button
                      onClick={() => { setConfirmingId(null); setConfirmOdds(""); }}
                      className="rounded-lg bg-white/5 p-1.5 text-muted-foreground/40 transition-colors hover:bg-white/10"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                ) : (
                  <>
                    {bet.odds_stale && (
                      <span title="Verificar odds antes de confirmar">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-400/60" />
                      </span>
                    )}
                    <button
                      onClick={() => { setConfirmingId(bet.id); setConfirmOdds(bet.odd_exec.toFixed(2)); }}
                      disabled={actionLoading === bet.id}
                      className="rounded-lg bg-emerald-500/10 px-2.5 py-1 text-[10px] font-semibold text-emerald-400 transition-colors hover:bg-emerald-500/20 disabled:opacity-50"
                    >
                      Confirmar
                    </button>
                    <button
                      onClick={() => handleSkip(bet.id)}
                      disabled={actionLoading === bet.id}
                      className="rounded-lg bg-white/5 px-2.5 py-1 text-[10px] font-semibold text-muted-foreground/40 transition-colors hover:bg-white/10 disabled:opacity-50"
                    >
                      Omitir
                    </button>
                  </>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
