import React, { useEffect, useState } from "react";
import { papertradeSummary } from "../../../api/papertrade";
import type { PapertradeSummaryResponse } from "../../../api/papertrade";

const fmt = (v: number | null | undefined, d = 2): string => {
  if (v == null || !Number.isFinite(v)) return "—";
  return v.toFixed(d);
};

const fmtPct = (v: number | null | undefined): string => {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(1)}%`;
};

export const DashboardPerformanceChart: React.FC = () => {
  const [data, setData] = useState<PapertradeSummaryResponse | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const res = await papertradeSummary();
        if (!cancelled) setData(res);
      } catch {
        if (!cancelled) setError(true);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="rounded-2xl bg-card border border-border p-6 flex flex-col">
      <h3 className="text-lg font-bold text-foreground mb-1">Papertrade Summary</h3>
      <p className="text-xs text-muted-foreground mb-4">Resultados acumulados</p>

      {loading && <p className="text-sm text-muted-foreground">Cargando...</p>}

      {!loading && error && (
        <p className="text-sm text-muted-foreground">No disponible</p>
      )}

      {!loading && !error && data && data.total_bets === 0 && (
        <p className="text-sm text-muted-foreground">No hay datos de papertrade todavía.</p>
      )}

      {!loading && !error && data && data.total_bets > 0 && (
        <>
          <div className="grid grid-cols-3 gap-3 mb-4">
            <div className="bg-muted rounded-lg p-2">
              <div className="text-[10px] text-muted-foreground uppercase">Total</div>
              <div className="text-foreground font-bold">{data.total_bets}</div>
            </div>
            <div className="bg-muted rounded-lg p-2">
              <div className="text-[10px] text-muted-foreground uppercase">W / L</div>
              <div className="text-foreground font-bold">
                <span className="text-primary">{data.wins}</span>
                {" / "}
                <span className="text-destructive">{data.losses}</span>
              </div>
            </div>
            <div className="bg-muted rounded-lg p-2">
              <div className="text-[10px] text-muted-foreground uppercase">Win Rate</div>
              <div className="text-foreground font-bold">{fmtPct(data.win_rate)}</div>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="bg-muted rounded-lg p-2">
              <div className="text-[10px] text-muted-foreground uppercase">ROI Sum</div>
              <div className="text-foreground font-bold">{fmt(data.roi_sum, 4)}</div>
            </div>
            <div className="bg-muted rounded-lg p-2">
              <div className="text-[10px] text-muted-foreground uppercase">ROI Avg</div>
              <div className="text-foreground font-bold">{fmt(data.roi_avg, 4)}</div>
            </div>
          </div>

          {data.breakdown_by_market.length > 0 && (
            <div>
              <div className="text-[10px] text-muted-foreground uppercase mb-2">By Market</div>
              <div className="space-y-1">
                {data.breakdown_by_market.map((m) => (
                  <div key={m.market_id} className="flex justify-between text-xs">
                    <span className="text-muted-foreground">{m.market_name}</span>
                    <span className="text-foreground font-medium">
                      {m.wins}W {m.losses}L · ROI {fmt(m.roi_sum, 3)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
