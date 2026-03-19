import React from "react";
import { BrainCircuit, Sigma } from "lucide-react";
import { PapertradeBetRow } from "../../../api/papertrade";

interface MLTransparencyProps {
  bet: PapertradeBetRow | null;
  className?: string;
}

export const MLTransparency: React.FC<MLTransparencyProps> = ({ bet, className = "" }) => {
  if (!bet) {
    return (
      <div className={`panel-analytic flex h-[320px] flex-col items-center justify-center rounded-[24px] p-6 ${className}`}>
        <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-white/5">
          <BrainCircuit className="h-7 w-7 text-white/30" />
        </div>
        <p className="text-sm font-medium text-white/56">Lectura del modelo</p>
        <p className="mt-1 max-w-[250px] text-center text-xs text-white/32">
          Selecciona un pick para revisar cómo Avenor compara precio de mercado y probabilidad calibrada.
        </p>
      </div>
    );
  }

  const impliedProb = 1 / bet.odd_exec;
  const modelProb = bet.fair_odds ? 1 / bet.fair_odds : 0;
  const edge = bet.edge || 0;
  const profitGivenWin = bet.odd_exec - 1;
  const probLosing = 1 - modelProb;
  const evCalculation = (modelProb * profitGivenWin) - (probLosing * 1);

  return (
    <div className={`panel-analytic rounded-[24px] p-6 ${className}`}>
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <div className="eyebrow">Lectura del modelo</div>
          <h3 className="mt-2 flex items-center gap-2 text-lg font-semibold text-white/90">
            <BrainCircuit className="h-5 w-5 text-primary" />
            Cómo Avenor valora esta oportunidad
          </h3>
          <p className="mt-2 text-xs leading-6 text-white/44">
            Comparación entre el precio del mercado, la probabilidad calibrada y el retorno esperado.
          </p>
        </div>
        <div className="rounded-2xl border border-white/8 bg-white/[0.03] px-4 py-3 text-right">
          <div className="text-[10px] uppercase tracking-[0.2em] text-white/36">Confianza</div>
          <div className="mt-1 font-mono text-lg font-semibold text-primary">
            {(modelProb * 100).toFixed(1)}%
          </div>
        </div>
      </div>

      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div className="panel-base rounded-xl p-3">
            <div className="mb-1 text-[10px] uppercase tracking-wider text-white/40">Mercado</div>
            <div className="text-xl font-semibold text-white/90">{bet.odd_exec.toFixed(2)}</div>
            <div className="mt-1 text-xs text-white/50">Implica {(impliedProb * 100).toFixed(1)}%</div>
          </div>

          <div className="rounded-xl border border-primary/18 bg-primary/[0.05] p-3">
            <div className="mb-1 text-[10px] uppercase tracking-wider text-primary/60">Modelo Avenor</div>
            <div className="text-xl font-semibold text-primary">{(modelProb * 100).toFixed(1)}%</div>
            <div className="mt-1 text-xs text-white/50">Probabilidad calibrada</div>
          </div>
        </div>

        <div className="rounded-xl border border-white/8 bg-white/[0.02] p-4">
          <div className="mb-2 flex justify-between text-xs">
            <span className="text-white/60">Ventaja estimada</span>
            <span className={`font-semibold ${edge >= 0 ? "text-emerald-400" : "text-red-400"}`}>
              {edge > 0 ? "+" : ""}
              {(edge * 100).toFixed(2)}%
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-white/[0.05]">
            <div className="h-full bg-white/20" style={{ width: `${impliedProb * 100}%` }} />
            <div
              className="relative -mt-2 h-2 rounded-full bg-gradient-to-r from-emerald-400/70 to-primary/50"
              style={{ width: `${Math.max(0, edge * 100)}%`, marginLeft: `${impliedProb * 100}%` }}
            />
          </div>
        </div>

        <div className="panel-base space-y-3 rounded-xl p-4">
          <div className="flex items-center gap-2 border-b border-white/10 pb-2 text-xs text-white/50">
            <Sigma className="h-3.5 w-3.5 text-primary/70" />
            <span>Fórmula de valor esperado</span>
            <span className="ml-auto truncate font-mono text-white/32">
              ({modelProb.toFixed(2)} × {profitGivenWin.toFixed(2)}) - ({probLosing.toFixed(2)} × 1.00)
            </span>
          </div>
          <div className="flex justify-between items-center pt-1">
            <span className="text-sm text-white/80">EV por unidad</span>
            <span className={`font-bold ${evCalculation > 0 ? "text-success" : "text-destructive"}`}>
              {evCalculation > 0 ? "+" : ""}
              {evCalculation.toFixed(3)}
            </span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-sm text-white/80">Stake sugerido</span>
            <span className="rounded border border-white/10 bg-white/10 px-2 py-0.5 text-xs font-medium text-white">
              {bet.stake != null ? `${(bet.stake * 100).toFixed(2)}%` : "N/D"}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
