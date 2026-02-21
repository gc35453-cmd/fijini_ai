import React, { useCallback, useEffect, useState } from "react";
import {
  papertradeListBets,
  papertradePick,
  papertradeSettle,
  papertradeSummary,
} from "../../api/papertrade";
import type {
  PapertradeBetRow,
  PapertradeListResponse,
  PapertradePickParams,
  PapertradePickResponse,
  PapertradeSummaryResponse,
} from "../../api/papertrade";
import apiClient from "../../lib/apiClient";

interface CalibrationBucket {
  bucket: string;
  n: number;
  mean_predicted: number;
  observed_rate: number;
  calibration_error: number;
}

interface CalibrationReport {
  n_samples: number;
  brier_score: number | null;
  log_loss: number | null;
  ece: number | null;
  buckets: CalibrationBucket[];
  by_market: Record<string, { n: number; brier_score: number; log_loss: number }>;
}

type PickFormState = {
  snapshot_date: string;
  market_id: string;
  min_edge: number;
  min_ev: number;
  min_odds: number;
  max_odds: number;
  max_bets_per_fixture: number;
  only_complete_baseline: boolean;
  include_incomplete: boolean;
  limit: number;
};

const DEFAULT_PICK_FORM: PickFormState = {
  snapshot_date: "",
  market_id: "",
  min_edge: 0.03,
  min_ev: 0.02,
  min_odds: 1.10,
  max_odds: 8.0,
  max_bets_per_fixture: 1,
  only_complete_baseline: true,
  include_incomplete: false,
  limit: 10,
};

const formatNum = (value: number | null | undefined, digits = 2): string => {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
};

const formatPct = (value: number | null | undefined): string => {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
};

const formatDate = (value: string | null | undefined): string => {
  if (!value) return "—";
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleString();
};

const resultLabel = (value: number | null): string => {
  if (value === 1) return "WIN";
  if (value === 0) return "LOSS";
  return "PENDING";
};

const resultClass = (value: number | null): string => {
  if (value === 1) return "text-primary";
  if (value === 0) return "text-destructive";
  return "text-muted-foreground";
};

export const PapertradePage: React.FC = () => {
  const [pickForm, setPickForm] = useState<PickFormState>(DEFAULT_PICK_FORM);
  const [summary, setSummary] = useState<PapertradeSummaryResponse | null>(null);
  const [bets, setBets] = useState<PapertradeListResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [pickRunning, setPickRunning] = useState<boolean>(false);
  const [settleRunning, setSettleRunning] = useState<boolean>(false);
  const [pickResult, setPickResult] = useState<PapertradePickResponse | null>(null);
  const [settleCount, setSettleCount] = useState<number | null>(null);
  const [clvUpdated, setClvUpdated] = useState<number | null>(null);
  const [calibration, setCalibration] = useState<CalibrationReport | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, betsRes, calibRes] = await Promise.all([
        papertradeSummary(),
        papertradeListBets({ limit: 200, offset: 0 }),
        apiClient.get<CalibrationReport>("/papertrade/calibration-report").then((r) => r.data).catch(() => null),
      ]);
      setSummary(summaryRes);
      setBets(betsRes);
      setCalibration(calibRes);
    } catch (err) {
      console.error("Error loading papertrade data", err);
      setError("No se pudo cargar papertrade.");
      setSummary(null);
      setBets(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handlePick = async () => {
    setPickRunning(true);
    setError(null);
    try {
      const payload: PapertradePickParams = {
        snapshot_date: pickForm.snapshot_date || undefined,
        market_id: pickForm.market_id ? Number(pickForm.market_id) : null,
        min_edge: Number.isFinite(pickForm.min_edge) ? pickForm.min_edge : 0,
        min_ev: Number.isFinite(pickForm.min_ev) ? pickForm.min_ev : 0,
        min_odds: Number.isFinite(pickForm.min_odds) ? pickForm.min_odds : undefined,
        max_odds: Number.isFinite(pickForm.max_odds) ? pickForm.max_odds : undefined,
        max_bets_per_fixture: Number.isFinite(pickForm.max_bets_per_fixture) ? pickForm.max_bets_per_fixture : undefined,
        only_complete_baseline: pickForm.only_complete_baseline,
        include_incomplete: pickForm.include_incomplete,
        limit: Math.max(1, Math.min(1000, Math.trunc(pickForm.limit))),
      };

      const res = await papertradePick(payload);
      setPickResult(res);
      await load();
    } catch (err) {
      console.error("Error running papertrade pick", err);
      setError("No se pudo ejecutar pick.");
    } finally {
      setPickRunning(false);
    }
  };

  const handleSettle = async () => {
    setSettleRunning(true);
    setError(null);
    try {
      const res = await papertradeSettle();
      setSettleCount(res.settled_count);
      setClvUpdated(res.clv_updated);
      await load();
    } catch (err) {
      console.error("Error running papertrade settle", err);
      setError("No se pudo ejecutar settle.");
    } finally {
      setSettleRunning(false);
    }
  };

  const betItems: PapertradeBetRow[] = bets?.items ?? [];

  return (
    <div className="px-6 py-6 space-y-6">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-bold text-foreground">Papertrade</h1>
        <div className="flex gap-2">
          <button
            type="button"
            className="px-4 py-2 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 text-sm disabled:opacity-60"
            onClick={handlePick}
            disabled={pickRunning || settleRunning}
          >
            {pickRunning ? "Picking..." : "Pick"}
          </button>
          <button
            type="button"
            className="px-4 py-2 rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 text-sm disabled:opacity-60"
            onClick={handleSettle}
            disabled={pickRunning || settleRunning}
          >
            {settleRunning ? "Settling..." : "Settle"}
          </button>
        </div>
      </div>

      {error && (
        <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      {pickResult && (
        <div className="bg-ring/10 border border-ring/30 rounded-xl p-3 text-sm text-foreground">
          Picked {pickResult.picked_rows_inserted} rows from snapshot {pickResult.snapshot_date_used} (candidates_seen=
          {pickResult.candidates_seen}, skipped_incomplete={pickResult.skipped_incomplete}, skipped_existing=
          {pickResult.skipped_existing}, skipped_correlated={pickResult.skipped_correlated}).
        </div>
      )}

      {settleCount != null && (
        <div className="bg-primary/10 border border-primary/30 rounded-xl p-3 text-sm text-primary">
          Settled rows: {settleCount}{clvUpdated != null ? `, CLV updated: ${clvUpdated}` : ""}
        </div>
      )}

      <section className="bg-muted border border-border rounded-2xl p-4 space-y-4">
        <h2 className="text-foreground font-semibold">Pick Bets</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-7 gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Snapshot date (optional)</span>
            <input
              type="text"
              placeholder="YYYY-MM-DD"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.snapshot_date}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, snapshot_date: e.target.value }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Market ID (optional)</span>
            <select
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.market_id}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, market_id: e.target.value }));
              }}
            >
              <option value="">All</option>
              <option value="1">1 - Match Winner</option>
              <option value="5">5 - Goals Over/Under</option>
              <option value="8">8 - Both Teams Score</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Min edge</span>
            <input
              type="number"
              step="0.01"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.min_edge}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, min_edge: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Min EV</span>
            <input
              type="number"
              step="0.01"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.min_ev}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, min_ev: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Limit</span>
            <input
              type="number"
              min={1}
              max={1000}
              step={1}
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.limit}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, limit: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Min odds</span>
            <input
              type="number"
              step="0.1"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.min_odds}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, min_odds: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Max odds</span>
            <input
              type="number"
              step="0.1"
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.max_odds}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, max_odds: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Max bets/fixture</span>
            <input
              type="number"
              min={1}
              step={1}
              className="bg-background border border-border rounded-lg px-3 py-2 text-foreground"
              value={pickForm.max_bets_per_fixture}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, max_bets_per_fixture: Number(e.target.value) }));
              }}
            />
          </label>

          <label className="flex items-center gap-2 text-sm text-muted-foreground mt-6">
            <input
              type="checkbox"
              checked={pickForm.only_complete_baseline}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, only_complete_baseline: e.target.checked }));
              }}
            />
            only_complete_baseline
          </label>

          <label className="flex items-center gap-2 text-sm text-muted-foreground mt-6">
            <input
              type="checkbox"
              checked={pickForm.include_incomplete}
              onChange={(e) => {
                setPickForm((prev) => ({ ...prev, include_incomplete: e.target.checked }));
              }}
            />
            include_incomplete
          </label>
        </div>
      </section>

      <section className="bg-muted border border-border rounded-2xl p-4">
        <h2 className="text-foreground font-semibold mb-3">Scoreboard</h2>
        {loading ? (
          <p className="text-muted-foreground">Loading summary...</p>
        ) : !summary ? (
          <p className="text-muted-foreground">No summary data.</p>
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3">
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">Total</div>
              <div className="text-foreground font-bold">{summary.total_bets}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">Pending</div>
              <div className="text-foreground font-bold">{summary.pending}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">Wins</div>
              <div className="text-primary font-bold">{summary.wins}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">Losses</div>
              <div className="text-destructive font-bold">{summary.losses}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">Win rate</div>
              <div className="text-foreground font-bold">{formatPct(summary.win_rate)}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">ROI sum</div>
              <div className="text-foreground font-bold">{formatNum(summary.roi_sum, 4)}</div>
            </div>
            <div className="bg-secondary rounded-lg p-3">
              <div className="text-xs text-muted-foreground">ROI avg</div>
              <div className="text-foreground font-bold">{formatNum(summary.roi_avg, 4)}</div>
            </div>
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <section className="bg-muted border border-border rounded-2xl p-4 overflow-x-auto">
          <h2 className="text-foreground font-semibold mb-3">Breakdown by Market</h2>
          <table className="w-full text-sm min-w-[420px]">
            <thead>
              <tr className="text-left text-muted-foreground border-b border-border">
                <th className="py-2 pr-3">Market</th>
                <th className="py-2 pr-3 text-right">n</th>
                <th className="py-2 pr-3 text-right">Wins</th>
                <th className="py-2 pr-3 text-right">Losses</th>
                <th className="py-2 pr-3 text-right">ROI sum</th>
              </tr>
            </thead>
            <tbody>
              {(summary?.breakdown_by_market ?? []).map((row) => (
                <tr key={`${row.market_id}-${row.market_name}`} className="border-b border-border">
                  <td className="py-2 pr-3 text-foreground">{row.market_id} - {row.market_name}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{row.n}</td>
                  <td className="py-2 pr-3 text-right text-primary">{row.wins}</td>
                  <td className="py-2 pr-3 text-right text-destructive">{row.losses}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(row.roi_sum, 4)}</td>
                </tr>
              ))}
              {!loading && (summary?.breakdown_by_market ?? []).length === 0 && (
                <tr>
                  <td colSpan={5} className="py-4 text-center text-muted-foreground">
                    No market breakdown yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>

        <section className="bg-muted border border-border rounded-2xl p-4 overflow-x-auto">
          <h2 className="text-foreground font-semibold mb-3">Breakdown by Bookmaker</h2>
          <table className="w-full text-sm min-w-[380px]">
            <thead>
              <tr className="text-left text-muted-foreground border-b border-border">
                <th className="py-2 pr-3">Bookmaker</th>
                <th className="py-2 pr-3 text-right">n</th>
                <th className="py-2 pr-3 text-right">ROI sum</th>
              </tr>
            </thead>
            <tbody>
              {(summary?.breakdown_by_book ?? []).map((row) => (
                <tr key={`${row.bookmaker_exec_id}-${row.bookmaker_exec_name}`} className="border-b border-border">
                  <td className="py-2 pr-3 text-foreground">{row.bookmaker_exec_id} - {row.bookmaker_exec_name}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{row.n}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(row.roi_sum, 4)}</td>
                </tr>
              ))}
              {!loading && (summary?.breakdown_by_book ?? []).length === 0 && (
                <tr>
                  <td colSpan={3} className="py-4 text-center text-muted-foreground">
                    No bookmaker breakdown yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
      </div>

      <section className="bg-muted border border-border rounded-2xl p-4 overflow-x-auto">
        <h2 className="text-foreground font-semibold mb-3">Recent Bets</h2>
        <table className="w-full min-w-[1300px] text-sm">
          <thead>
            <tr className="text-left text-muted-foreground border-b border-border">
              <th className="py-2 pr-3">Picked</th>
              <th className="py-2 pr-3">Fixture</th>
              <th className="py-2 pr-3">Market</th>
              <th className="py-2 pr-3">Selection</th>
              <th className="py-2 pr-3 text-right">Odd</th>
              <th className="py-2 pr-3 text-right">Edge</th>
              <th className="py-2 pr-3 text-right">EV</th>
              <th className="py-2 pr-3 text-right">Stake</th>
              <th className="py-2 pr-3">Result</th>
              <th className="py-2 pr-3 text-right">ROI</th>
              <th className="py-2 pr-3 text-right">CLV</th>
              <th className="py-2 pr-3">Note</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td colSpan={12} className="py-6 text-center text-muted-foreground">
                  Loading bets...
                </td>
              </tr>
            )}
            {!loading &&
              betItems.map((bet) => (
                <tr key={bet.id} className="border-b border-border">
                  <td className="py-2 pr-3 text-muted-foreground">{formatDate(bet.picked_at_utc)}</td>
                  <td className="py-2 pr-3 text-foreground">{bet.fixture_id}</td>
                  <td className="py-2 pr-3 text-foreground">{bet.market_id} - {bet.market_name}</td>
                  <td className="py-2 pr-3 text-foreground">{bet.selection}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(bet.odd_exec, 2)}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatPct(bet.edge)}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatPct(bet.ev_market)}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(bet.stake, 2)}</td>
                  <td className={`py-2 pr-3 font-medium ${resultClass(bet.result)}`}>{resultLabel(bet.result)}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatNum(bet.roi, 4)}</td>
                  <td className="py-2 pr-3 text-right text-foreground">{formatPct(bet.clv)}</td>
                  <td className="py-2 pr-3 text-xs text-accent-amber">{bet.note ?? "—"}</td>
                </tr>
              ))}
            {!loading && betItems.length === 0 && (
              <tr>
                <td colSpan={12} className="py-6 text-center text-muted-foreground">
                  No paper bets yet. Run Pick to create candidates.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>

      {/* Calibration Report */}
      <section className="bg-muted border border-border rounded-2xl p-4">
        <h2 className="text-foreground font-semibold mb-3">Calibration Report</h2>
        {!calibration || calibration.n_samples === 0 ? (
          <p className="text-sm text-muted-foreground">
            {loading ? "Loading..." : "No settled signals with probabilities yet."}
          </p>
        ) : (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
              <div className="bg-secondary rounded-lg p-3">
                <div className="text-xs text-muted-foreground">Samples</div>
                <div className="text-foreground font-bold">{calibration.n_samples}</div>
              </div>
              <div className="bg-secondary rounded-lg p-3">
                <div className="text-xs text-muted-foreground">Brier Score</div>
                <div className="text-foreground font-bold">{formatNum(calibration.brier_score, 4)}</div>
              </div>
              <div className="bg-secondary rounded-lg p-3">
                <div className="text-xs text-muted-foreground">Log Loss</div>
                <div className="text-foreground font-bold">{formatNum(calibration.log_loss, 4)}</div>
              </div>
              <div className="bg-secondary rounded-lg p-3">
                <div className="text-xs text-muted-foreground">ECE</div>
                <div className="text-foreground font-bold">{formatNum(calibration.ece, 4)}</div>
              </div>
            </div>

            {calibration.buckets.length > 0 && (
              <div className="overflow-x-auto mb-4">
                <h3 className="text-sm text-muted-foreground mb-2">Reliability Buckets</h3>
                <table className="w-full text-sm min-w-[500px]">
                  <thead>
                    <tr className="text-left text-muted-foreground border-b border-border">
                      <th className="py-2 pr-3">Bucket</th>
                      <th className="py-2 pr-3 text-right">n</th>
                      <th className="py-2 pr-3 text-right">Mean Pred</th>
                      <th className="py-2 pr-3 text-right">Obs Rate</th>
                      <th className="py-2 pr-3 text-right">Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {calibration.buckets.map((b) => (
                      <tr key={b.bucket} className="border-b border-border">
                        <td className="py-2 pr-3 text-foreground">{b.bucket}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{b.n}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{formatNum(b.mean_predicted, 4)}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{formatNum(b.observed_rate, 4)}</td>
                        <td className="py-2 pr-3 text-right text-foreground">{formatNum(b.calibration_error, 4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {Object.keys(calibration.by_market).length > 0 && (
              <div>
                <h3 className="text-sm text-muted-foreground mb-2">By Market</h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {Object.entries(calibration.by_market).map(([mid, m]) => (
                    <div key={mid} className="bg-secondary rounded-lg p-3 border border-border">
                      <div className="text-xs text-muted-foreground">Market {mid}</div>
                      <div className="text-foreground text-sm">
                        n={m.n} · Brier={formatNum(m.brier_score, 4)} · LL={formatNum(m.log_loss, 4)}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
};
