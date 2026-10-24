#!/usr/bin/env python3
"""Compute technical + quantitative audit metrics for Avenor.ai.

This script is read-only over the SQLite DB and produces:
- JSON summary with current metrics
- Optional Markdown table (metric / current value / threshold / status)
- Phase Go/No-Go evaluation
- Final recommendation (NO APTO / APTO CON RESTRICCIONES / APTO)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_DB_PATH = "database/avenor.db"
DEFAULT_HEALTH_LOG = "docs/audit_artifacts/health_checks.csv"
EPSILON = 1e-15


@dataclass(frozen=True)
class Gate:
    metric: str
    label: str
    op: str
    threshold: float
    unit: str = "ratio"  # ratio | count | hours | ms | score


PHASE_DEFINITIONS: Sequence[Tuple[str, Sequence[Gate]]] = (
    (
        "Fase 1 - Calidad de Datos",
        (
            Gate("signals_total", "Senales disponibles", ">=", 1000.0, "count"),
            Gate("data_coverage", "Cobertura de datos prematch completos", ">=", 0.985, "ratio"),
            Gate("null_rate", "Tasa global de nulos prematch", "<=", 0.010, "ratio"),
            Gate("freshness_hours", "Freshness de senales (horas)", "<=", 24.0, "hours"),
        ),
    ),
    (
        "Fase 2 - Validacion Offline/Backtest",
        (
            Gate("offline_bets", "Muestra de apuestas backtest", ">=", 500.0, "count"),
            Gate("offline_net_roi", "ROI neto offline", ">=", 0.030, "ratio"),
            Gate("offline_hit_rate", "Hit rate offline", ">=", 0.500, "ratio"),
            Gate("offline_sharpe", "Sharpe offline", ">=", 0.800, "score"),
            Gate("offline_max_drawdown", "Max drawdown offline", "<=", 0.150, "ratio"),
            Gate("offline_brier", "Brier score offline", "<=", 0.220, "score"),
            Gate("offline_ece", "ECE offline", "<=", 0.040, "score"),
        ),
    ),
    (
        "Fase 3 - Paper Trading Controlado",
        (
            Gate("paper_settled_bets", "Apuestas liquidadas paper", ">=", 150.0, "count"),
            Gate("paper_net_roi", "ROI neto paper", ">=", 0.020, "ratio"),
            Gate("paper_hit_rate", "Hit rate paper", ">=", 0.500, "ratio"),
            Gate("paper_avg_clv", "CLV medio paper", ">=", 0.003, "ratio"),
            Gate("paper_beat_close_rate", "Beat close rate paper", ">=", 0.530, "ratio"),
            Gate("paper_max_drawdown", "Max drawdown paper", "<=", 0.120, "ratio"),
            Gate("paper_brier", "Brier score paper", "<=", 0.210, "score"),
            Gate("paper_ece", "ECE paper", "<=", 0.035, "score"),
            Gate("availability", "Disponibilidad operacional", ">=", 0.990, "ratio"),
            Gate("operational_error_rate", "Tasa de errores operativos", "<=", 0.020, "ratio"),
        ),
    ),
    (
        "Fase 4 - Shadow-Live (sin dinero)",
        (
            Gate("shadow_settled_bets", "Apuestas shadow liquidadas", ">=", 120.0, "count"),
            Gate("shadow_net_roi", "ROI neto shadow", ">=", 0.015, "ratio"),
            Gate("shadow_hit_rate", "Hit rate shadow", ">=", 0.500, "ratio"),
            Gate("shadow_avg_clv", "CLV medio shadow", ">=", 0.005, "ratio"),
            Gate("shadow_max_drawdown", "Max drawdown shadow", "<=", 0.100, "ratio"),
            Gate("shadow_brier", "Brier score shadow", "<=", 0.205, "score"),
            Gate("shadow_ece", "ECE shadow", "<=", 0.030, "score"),
            Gate("availability", "Disponibilidad operacional", ">=", 0.995, "ratio"),
            Gate("operational_error_rate", "Tasa de errores operativos", "<=", 0.010, "ratio"),
            Gate("health_latency_p95_ms", "Latencia p95 de healthcheck", "<=", 800.0, "ms"),
        ),
    ),
    (
        "Fase 5 - Dinero Real Limitado",
        (
            Gate("live_settled_bets", "Apuestas reales liquidadas", ">=", 100.0, "count"),
            Gate("live_net_roi", "ROI neto real", ">=", 0.000, "ratio"),
            Gate("live_hit_rate", "Hit rate real", ">=", 0.500, "ratio"),
            Gate("live_avg_clv", "CLV medio real", ">=", 0.003, "ratio"),
            Gate("live_max_drawdown", "Max drawdown real", "<=", 0.080, "ratio"),
            Gate("live_brier", "Brier score real", "<=", 0.200, "score"),
            Gate("live_ece", "ECE real", "<=", 0.030, "score"),
            Gate("availability", "Disponibilidad operacional", ">=", 0.997, "ratio"),
            Gate("operational_error_rate", "Tasa de errores operativos", "<=", 0.005, "ratio"),
        ),
    ),
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compute audit metrics and Go/No-Go status.")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help=f"SQLite DB path (default: {DEFAULT_DB_PATH})")
    parser.add_argument("--start-date", default=None, help="Date filter start (YYYY-MM-DD).")
    parser.add_argument("--end-date", default=None, help="Date filter end (YYYY-MM-DD).")
    parser.add_argument("--health-log", default=DEFAULT_HEALTH_LOG, help="CSV file with health checks.")
    parser.add_argument("--output-json", default=None, help="Path to save full JSON report.")
    parser.add_argument("--output-md", default=None, help="Path to save Markdown table report.")
    parser.add_argument("--min-edge", type=float, default=0.03, help="Offline metric filter: edge >= min-edge.")
    parser.add_argument("--min-ev", type=float, default=0.02, help="Offline metric filter: ev_market >= min-ev.")
    parser.add_argument("--min-odds", type=float, default=1.10, help="Offline metric filter: odd_exec >= min-odds.")
    parser.add_argument("--max-odds", type=float, default=8.0, help="Offline metric filter: odd_exec <= max-odds.")
    return parser.parse_args()


def _safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes", "y", "ok"}


def _parse_iso8601(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        try:
            return datetime.strptime(str(value), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    try:
        rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    except sqlite3.OperationalError:
        return set()
    return {str(row[1]) for row in rows}


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table' AND name = ?
        """,
        (str(table_name),),
    ).fetchone()
    return row is not None


def _date_filter_sql(column_expr: str, start_date: Optional[str], end_date: Optional[str]) -> Tuple[str, List[Any]]:
    where: List[str] = []
    params: List[Any] = []
    if start_date:
        where.append(f"date({column_expr}) >= date(?)")
        params.append(start_date)
    if end_date:
        where.append(f"date({column_expr}) <= date(?)")
        params.append(end_date)
    if not where:
        return "", params
    return " AND " + " AND ".join(where), params


def _mean(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    return float(sum(values) / len(values))


def _sample_std(values: Sequence[float]) -> Optional[float]:
    n = len(values)
    if n < 2:
        return None
    mu = float(sum(values) / n)
    var = sum((value - mu) ** 2 for value in values) / (n - 1)
    if var < 0:
        return None
    return math.sqrt(var)


def _compute_ece_and_brier(prob_obs: Sequence[Tuple[float, int]], bucket_width: float = 0.1) -> Dict[str, Optional[float]]:
    if not prob_obs:
        return {
            "n": 0,
            "brier": None,
            "ece": None,
        }

    bucket_data: Dict[str, Dict[str, float]] = defaultdict(lambda: {"sum_p": 0.0, "sum_o": 0.0, "n": 0.0})
    brier_sum = 0.0

    for raw_prob, outcome in prob_obs:
        p = max(EPSILON, min(1.0 - EPSILON, float(raw_prob)))
        o = 1 if int(outcome) == 1 else 0
        brier_sum += (p - o) ** 2

        bucket_lower = math.floor(p / bucket_width) * bucket_width
        bucket_key = f"{bucket_lower:.2f}-{bucket_lower + bucket_width:.2f}"
        bd = bucket_data[bucket_key]
        bd["sum_p"] += p
        bd["sum_o"] += float(o)
        bd["n"] += 1.0

    n_total = len(prob_obs)
    ece_sum = 0.0
    for bd in bucket_data.values():
        n_bucket = int(bd["n"])
        if n_bucket <= 0:
            continue
        mean_pred = bd["sum_p"] / n_bucket
        mean_obs = bd["sum_o"] / n_bucket
        ece_sum += n_bucket * abs(mean_pred - mean_obs)

    return {
        "n": n_total,
        "brier": brier_sum / n_total,
        "ece": ece_sum / n_total if n_total > 0 else None,
    }


def _compute_drawdown_from_pnl(pnls: Sequence[float], initial_equity: float = 100.0) -> Optional[float]:
    if not pnls:
        return None
    equity = float(initial_equity)
    peak = float(initial_equity)
    max_drawdown = 0.0
    for pnl in pnls:
        equity += float(pnl)
        peak = max(peak, equity)
        if peak <= 0:
            continue
        drawdown = (peak - equity) / peak
        max_drawdown = max(max_drawdown, drawdown)
    return max_drawdown


def compute_data_quality_metrics(
    conn: sqlite3.Connection,
    *,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    where_sql, params = _date_filter_sql("snapshot_date", start_date, end_date)
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total_rows,
            SUM(CASE WHEN odd_exec IS NOT NULL
                      AND edge IS NOT NULL
                      AND ev_market IS NOT NULL
                      AND p_ref_raw IS NOT NULL
                      AND kickoff_utc IS NOT NULL
                THEN 1 ELSE 0 END) AS complete_rows,
            SUM(CASE WHEN odd_exec IS NULL THEN 1 ELSE 0 END) AS odd_exec_nulls,
            SUM(CASE WHEN edge IS NULL THEN 1 ELSE 0 END) AS edge_nulls,
            SUM(CASE WHEN ev_market IS NULL THEN 1 ELSE 0 END) AS ev_nulls,
            SUM(CASE WHEN outcome IS NULL THEN 1 ELSE 0 END) AS outcome_nulls,
            SUM(CASE WHEN p_ref_raw IS NULL THEN 1 ELSE 0 END) AS p_ref_raw_nulls,
            SUM(CASE WHEN kickoff_utc IS NULL THEN 1 ELSE 0 END) AS kickoff_nulls,
            MAX(computed_at_utc) AS last_computed_at_utc
        FROM prematch_value_signals
        WHERE 1=1
        {where_sql}
        """,
        params,
    ).fetchone()

    total_rows = int(row[0] or 0)
    complete_rows = int(row[1] or 0)
    odd_exec_nulls = int(row[2] or 0)
    edge_nulls = int(row[3] or 0)
    ev_nulls = int(row[4] or 0)
    outcome_nulls = int(row[5] or 0)
    p_ref_raw_nulls = int(row[6] or 0)
    kickoff_nulls = int(row[7] or 0)
    null_counts = [odd_exec_nulls, edge_nulls, ev_nulls, p_ref_raw_nulls, kickoff_nulls]
    fields_tracked = 5
    null_cells = sum(null_counts)

    coverage = (complete_rows / total_rows) if total_rows > 0 else None
    null_rate = (null_cells / (total_rows * fields_tracked)) if total_rows > 0 else None
    resolution_complete_rows = total_rows - outcome_nulls
    resolution_coverage = (resolution_complete_rows / total_rows) if total_rows > 0 else None

    freshness_hours: Optional[float] = None
    last_computed = row[8]
    dt = _parse_iso8601(last_computed)
    if dt is not None:
        freshness_hours = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0

    return {
        "signals_total": total_rows,
        "data_complete_rows": complete_rows,
        "data_prematch_complete_rows": complete_rows,
        "data_coverage": coverage,
        "null_rate": null_rate,
        "resolution_complete_rows": resolution_complete_rows,
        "resolution_coverage": resolution_coverage,
        "data_freshness_timestamp": str(last_computed) if last_computed is not None else None,
        "freshness_hours": freshness_hours,
        "data_null_breakdown": {
            "odd_exec_nulls": odd_exec_nulls,
            "edge_nulls": edge_nulls,
            "ev_market_nulls": ev_nulls,
            "outcome_nulls": outcome_nulls,
            "p_ref_raw_nulls": p_ref_raw_nulls,
            "kickoff_utc_nulls": kickoff_nulls,
        },
    }


def _model_prob_from_signal_row(row: sqlite3.Row) -> Optional[float]:
    fair_odds = _safe_float(row["fair_odds"])
    if fair_odds is not None and fair_odds > 0:
        p = 1.0 / fair_odds
        if 0.0 <= p <= 1.0:
            return p
    p_ref_raw = _safe_float(row["p_ref_raw"])
    if p_ref_raw is not None and 0.0 <= p_ref_raw <= 1.0:
        return p_ref_raw
    return None


def compute_offline_backtest_metrics(
    conn: sqlite3.Connection,
    *,
    start_date: Optional[str],
    end_date: Optional[str],
    min_edge: float,
    min_ev: float,
    min_odds: float,
    max_odds: float,
) -> Dict[str, Any]:
    where_sql, date_params = _date_filter_sql("snapshot_date", start_date, end_date)
    params: List[Any] = [float(min_edge), float(min_ev), float(min_odds), float(max_odds), *date_params]
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        SELECT
            snapshot_date,
            fixture_id,
            market_id,
            selection,
            odd_exec,
            fair_odds,
            p_ref_raw,
            outcome
        FROM prematch_value_signals
        WHERE outcome IS NOT NULL
          AND edge IS NOT NULL
          AND edge >= ?
          AND ev_market IS NOT NULL
          AND ev_market >= ?
          AND odd_exec IS NOT NULL
          AND odd_exec >= ?
          AND odd_exec <= ?
          {where_sql}
        ORDER BY snapshot_date ASC, fixture_id ASC, market_id ASC, id ASC
        """,
        params,
    ).fetchall()

    settled = 0
    wins = 0
    unit_returns: List[float] = []
    pnls: List[float] = []
    prob_obs: List[Tuple[float, int]] = []

    for row in rows:
        odd_exec = _safe_float(row["odd_exec"])
        outcome = _safe_int(row["outcome"])
        if odd_exec is None or odd_exec <= 1.0 or outcome not in {0, 1}:
            continue

        settled += 1
        if outcome == 1:
            wins += 1
        unit_ret = (odd_exec - 1.0) if outcome == 1 else -1.0
        unit_returns.append(unit_ret)
        pnls.append(unit_ret)  # Fixed 1u stake.

        model_prob = _model_prob_from_signal_row(row)
        if model_prob is not None:
            prob_obs.append((model_prob, outcome))

    roi_net = _mean(unit_returns) if unit_returns else None
    hit_rate = (wins / settled) if settled > 0 else None
    std_ret = _sample_std(unit_returns)
    sharpe = (float(roi_net) / std_ret) if roi_net is not None and std_ret and std_ret > 0 else None
    max_drawdown = _compute_drawdown_from_pnl(pnls)
    calib = _compute_ece_and_brier(prob_obs)

    return {
        "offline_bets": settled,
        "offline_net_roi": roi_net,
        "offline_hit_rate": hit_rate,
        "offline_sharpe": sharpe,
        "offline_max_drawdown": max_drawdown,
        "offline_brier": calib["brier"],
        "offline_ece": calib["ece"],
        "offline_calibration_samples": calib["n"],
    }


def _build_paper_query(columns: set[str], *, start_date: Optional[str], end_date: Optional[str]) -> Tuple[str, List[Any]]:
    select_cols = [
        "pb.id",
        "pb.snapshot_date",
        "pb.fixture_id",
        "pb.market_id",
        "pb.selection",
        "pb.odd_exec",
        "pb.result",
        "pb.roi",
        "pb.fair_odds AS pb_fair_odds",
    ]
    if "model_prob" in columns:
        select_cols.append("pb.model_prob AS pb_model_prob")
    else:
        select_cols.append("NULL AS pb_model_prob")
    if "stake" in columns:
        select_cols.append("pb.stake")
    else:
        select_cols.append("NULL AS stake")
    if "clv" in columns:
        select_cols.append("pb.clv")
    else:
        select_cols.append("NULL AS clv")

    where_sql, date_params = _date_filter_sql("pb.snapshot_date", start_date, end_date)
    query = f"""
    SELECT
        {", ".join(select_cols)}
    FROM paper_bets pb
    WHERE pb.result IS NOT NULL
    {where_sql}
    ORDER BY pb.snapshot_date ASC, pb.id ASC
    """
    return query, date_params


def _prob_from_paper_row(row: sqlite3.Row) -> Optional[float]:
    pb_fair = _safe_float(row["pb_fair_odds"])
    if pb_fair is not None and pb_fair > 0:
        p = 1.0 / pb_fair
        if 0.0 <= p <= 1.0:
            return p

    pb_model_prob = _safe_float(row["pb_model_prob"])
    if pb_model_prob is not None and 0.0 <= pb_model_prob <= 1.0:
        return pb_model_prob
    return None


def compute_paper_metrics(
    conn: sqlite3.Connection,
    *,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    if not _table_exists(conn, "paper_bets"):
        return {
            "paper_settled_bets": None,
            "paper_net_roi": None,
            "paper_hit_rate": None,
            "paper_sharpe": None,
            "paper_max_drawdown": None,
            "paper_avg_clv": None,
            "paper_beat_close_rate": None,
            "paper_brier": None,
            "paper_ece": None,
            "paper_calibration_samples": 0,
            "paper_missing_source": "paper_bets table not found",
        }

    columns = _table_columns(conn, "paper_bets")
    query, params = _build_paper_query(columns, start_date=start_date, end_date=end_date)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(query, params).fetchall()

    settled = 0
    wins = 0
    total_stake = 0.0
    total_pnl = 0.0
    unit_returns: List[float] = []
    pnls: List[float] = []
    clv_values: List[float] = []
    prob_obs: List[Tuple[float, int]] = []

    for row in rows:
        odd_exec = _safe_float(row["odd_exec"])
        outcome = _safe_int(row["result"])
        if odd_exec is None or odd_exec <= 1.0 or outcome not in {0, 1}:
            continue

        settled += 1
        if outcome == 1:
            wins += 1

        stake = _safe_float(row["stake"])
        if stake is None or stake <= 0:
            stake = 1.0

        raw_roi = _safe_float(row["roi"])
        if raw_roi is None:
            pnl = stake * (odd_exec - 1.0) if outcome == 1 else -stake
        else:
            pnl = raw_roi

        total_stake += stake
        total_pnl += pnl
        unit_return = pnl / stake if stake > 0 else 0.0
        unit_returns.append(unit_return)
        pnls.append(pnl)

        clv = _safe_float(row["clv"])
        if clv is not None:
            clv_values.append(clv)

        model_prob = _prob_from_paper_row(row)
        if model_prob is not None:
            prob_obs.append((model_prob, outcome))

    net_roi = (total_pnl / total_stake) if total_stake > 0 else None
    hit_rate = (wins / settled) if settled > 0 else None
    std_ret = _sample_std(unit_returns)
    sharpe = (float(_mean(unit_returns)) / std_ret) if unit_returns and std_ret and std_ret > 0 else None
    max_drawdown = _compute_drawdown_from_pnl(pnls)

    avg_clv = _mean(clv_values)
    beat_close_rate = (sum(1 for value in clv_values if value > 0) / len(clv_values)) if clv_values else None
    calib = _compute_ece_and_brier(prob_obs)

    return {
        "paper_settled_bets": settled,
        "paper_net_roi": net_roi,
        "paper_hit_rate": hit_rate,
        "paper_sharpe": sharpe,
        "paper_max_drawdown": max_drawdown,
        "paper_avg_clv": avg_clv,
        "paper_beat_close_rate": beat_close_rate,
        "paper_brier": calib["brier"],
        "paper_ece": calib["ece"],
        "paper_calibration_samples": calib["n"],
        "paper_clv_samples": len(clv_values),
    }


def _compute_shadow_placeholder(conn: sqlite3.Connection) -> Dict[str, Any]:
    if not _table_exists(conn, "shadow_bets"):
        return {
            "shadow_settled_bets": None,
            "shadow_net_roi": None,
            "shadow_hit_rate": None,
            "shadow_avg_clv": None,
            "shadow_max_drawdown": None,
            "shadow_brier": None,
            "shadow_ece": None,
            "shadow_missing_source": "shadow_bets table not found",
        }
    # Table exists but no schema contract currently enforced in this repo.
    return {
        "shadow_settled_bets": None,
        "shadow_net_roi": None,
        "shadow_hit_rate": None,
        "shadow_avg_clv": None,
        "shadow_max_drawdown": None,
        "shadow_brier": None,
        "shadow_ece": None,
        "shadow_missing_source": "shadow_bets schema unsupported (define result/odds/stake/model_prob/clv columns)",
    }


def compute_live_metrics_from_legacy_bets(
    conn: sqlite3.Connection,
    *,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    if not _table_exists(conn, "bets"):
        return {
            "live_settled_bets": None,
            "live_net_roi": None,
            "live_hit_rate": None,
            "live_avg_clv": None,
            "live_max_drawdown": None,
            "live_brier": None,
            "live_ece": None,
            "live_missing_source": "bets table not found",
        }

    where_sql, params = _date_filter_sql("fecha", start_date, end_date)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        SELECT
            fecha,
            odds,
            probability,
            bet_size,
            result,
            roi
        FROM bets
        WHERE 1=1
        {where_sql}
        ORDER BY fecha ASC
        """,
        params,
    ).fetchall()

    settled = 0
    wins = 0
    total_stake = 0.0
    total_pnl = 0.0
    unit_returns: List[float] = []
    pnls: List[float] = []
    prob_obs: List[Tuple[float, int]] = []

    for row in rows:
        result_text = str(row["result"] or "").strip().lower()
        if result_text not in {"win", "loss"}:
            continue

        settled += 1
        outcome = 1 if result_text == "win" else 0
        if outcome == 1:
            wins += 1

        stake = _safe_float(row["bet_size"])
        if stake is None or stake <= 0:
            stake = 1.0

        roi = _safe_float(row["roi"])
        odds = _safe_float(row["odds"])
        if roi is not None:
            unit_return = roi
            pnl = stake * roi
        elif odds is not None and odds > 1:
            unit_return = (odds - 1.0) if outcome == 1 else -1.0
            pnl = stake * unit_return
        else:
            unit_return = 0.0
            pnl = 0.0

        total_stake += stake
        total_pnl += pnl
        unit_returns.append(unit_return)
        pnls.append(pnl)

        probability = _safe_float(row["probability"])
        if probability is not None and 0.0 <= probability <= 1.0:
            prob_obs.append((probability, outcome))

    net_roi = (total_pnl / total_stake) if total_stake > 0 else None
    hit_rate = (wins / settled) if settled > 0 else None
    std_ret = _sample_std(unit_returns)
    sharpe = (float(_mean(unit_returns)) / std_ret) if unit_returns and std_ret and std_ret > 0 else None
    max_drawdown = _compute_drawdown_from_pnl(pnls)
    calib = _compute_ece_and_brier(prob_obs)

    return {
        "live_settled_bets": settled,
        "live_net_roi": net_roi,
        "live_hit_rate": hit_rate,
        "live_sharpe": sharpe,
        "live_avg_clv": None,  # Legacy bets table has no CLV.
        "live_max_drawdown": max_drawdown,
        "live_brier": calib["brier"],
        "live_ece": calib["ece"],
        "live_calibration_samples": calib["n"],
    }


def _filter_window_date(raw_timestamp: Any, start_date: Optional[str], end_date: Optional[str]) -> bool:
    dt = _parse_iso8601(raw_timestamp)
    if dt is None:
        return False
    d = dt.date().isoformat()
    if start_date and d < start_date:
        return False
    if end_date and d > end_date:
        return False
    return True


def _percentile(values: Sequence[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    sorted_vals = sorted(float(value) for value in values)
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    p = max(0.0, min(1.0, float(percentile)))
    idx = int(math.ceil(p * len(sorted_vals))) - 1
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return sorted_vals[idx]


def _load_health_log_metrics(
    health_log_path: str,
    *,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    path = Path(health_log_path)
    if not path.exists():
        return {
            "availability": None,
            "operational_error_rate": None,
            "health_latency_p95_ms": None,
            "health_checks_total": 0,
            "health_checks_ok": 0,
            "health_checks_source": f"missing file: {path}",
        }

    total = 0
    ok = 0
    latencies: List[float] = []

    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            ts = row.get("timestamp_utc") or row.get("timestamp") or row.get("ts")
            if not _filter_window_date(ts, start_date, end_date):
                continue
            total += 1
            if _is_truthy(row.get("ok")):
                ok += 1
            latency = _safe_float(row.get("latency_ms"))
            if latency is not None:
                latencies.append(latency)

    if total <= 0:
        return {
            "availability": None,
            "operational_error_rate": None,
            "health_latency_p95_ms": None,
            "health_checks_total": 0,
            "health_checks_ok": 0,
            "health_checks_source": f"no rows in date window from {path}",
        }

    availability = ok / total
    error_rate = (total - ok) / total
    p95_ms = _percentile(latencies, 0.95)
    return {
        "availability": availability,
        "operational_error_rate": error_rate,
        "health_latency_p95_ms": p95_ms,
        "health_checks_total": total,
        "health_checks_ok": ok,
        "health_checks_source": str(path),
    }


def _load_logs_error_rate(
    conn: sqlite3.Connection,
    *,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    if not _table_exists(conn, "logs"):
        return {
            "logs_total": 0,
            "logs_error_count": 0,
            "logs_error_rate": None,
            "logs_source": "logs table not found",
        }

    where_sql, params = _date_filter_sql("timestamp", start_date, end_date)
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN UPPER(COALESCE(level, '')) IN ('ERROR', 'CRITICAL') THEN 1 ELSE 0 END) AS errors
        FROM logs
        WHERE 1=1
        {where_sql}
        """,
        params,
    ).fetchone()

    total = int(row[0] or 0)
    errors = int(row[1] or 0)
    error_rate = (errors / total) if total > 0 else None
    return {
        "logs_total": total,
        "logs_error_count": errors,
        "logs_error_rate": error_rate,
        "logs_source": "logs table",
    }


def compute_operational_metrics(
    conn: sqlite3.Connection,
    *,
    health_log_path: str,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    health = _load_health_log_metrics(health_log_path, start_date=start_date, end_date=end_date)
    logs = _load_logs_error_rate(conn, start_date=start_date, end_date=end_date)

    out: Dict[str, Any] = {}
    out.update(health)
    out.update(logs)

    # Fallback for error-rate only: use logs when health log is missing.
    if out.get("operational_error_rate") is None and out.get("logs_error_rate") is not None:
        out["operational_error_rate"] = out["logs_error_rate"]
    return out


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == ">=":
        return value >= threshold
    if op == "<=":
        return value <= threshold
    raise ValueError(f"Unsupported op: {op}")


def _format_numeric(value: Optional[float], unit: str) -> str:
    if value is None:
        return "pendiente"
    if unit == "count":
        return str(int(round(value)))
    if unit == "ratio":
        return f"{value * 100:.2f}%"
    if unit == "hours":
        return f"{value:.2f} h"
    if unit == "ms":
        return f"{value:.1f} ms"
    return f"{value:.6f}"


def _threshold_display(threshold: float, op: str, unit: str) -> str:
    if unit == "count":
        text = str(int(round(threshold)))
    elif unit == "ratio":
        text = f"{threshold * 100:.2f}%"
    elif unit == "hours":
        text = f"{threshold:.2f} h"
    elif unit == "ms":
        text = f"{threshold:.1f} ms"
    else:
        text = f"{threshold:.6f}"
    return f"{op} {text}"


def evaluate_phases(metrics: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    phases: List[Dict[str, Any]] = []
    table_rows: List[Dict[str, Any]] = []

    for phase_name, gates in PHASE_DEFINITIONS:
        gate_outcomes: List[Dict[str, Any]] = []
        phase_has_fail = False
        phase_has_pending = False

        for gate in gates:
            raw_value = metrics.get(gate.metric)
            numeric_value = _safe_float(raw_value)
            if numeric_value is None:
                status = "PENDIENTE"
                passed = False
                phase_has_pending = True
            else:
                passed = _compare(numeric_value, gate.op, gate.threshold)
                status = "OK" if passed else "FAIL"
                if not passed:
                    phase_has_fail = True

            gate_result = {
                "metric_key": gate.metric,
                "metric": gate.label,
                "value": numeric_value,
                "threshold": gate.threshold,
                "op": gate.op,
                "unit": gate.unit,
                "status": status,
            }
            gate_outcomes.append(gate_result)
            table_rows.append({
                "fase": phase_name,
                "metrica": gate.label,
                "valor_actual": _format_numeric(numeric_value, gate.unit),
                "umbral": _threshold_display(gate.threshold, gate.op, gate.unit),
                "estado": status,
            })

        phase_decision = "GO"
        if phase_has_fail or phase_has_pending:
            phase_decision = "NO-GO"

        phases.append(
            {
                "fase": phase_name,
                "decision": phase_decision,
                "gates": gate_outcomes,
            }
        )

    return phases, table_rows


def final_recommendation(phases: Sequence[Dict[str, Any]]) -> str:
    if not phases:
        return "NO APTO"

    decisions = [str(phase.get("decision") or "") for phase in phases]
    if all(decision == "GO" for decision in decisions):
        return "APTO"

    hard_fail = any(decision == "NO-GO" for decision in decisions[:3])
    if hard_fail:
        return "NO APTO"

    # Phases 1-3 pass, but 4-5 are pending/fail.
    return "APTO CON RESTRICCIONES"


def render_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# Estado de Auditoria Tecnica + Cuantitativa")
    lines.append("")
    lines.append(f"- Ventana analizada: `{report['window']['start_date']} -> {report['window']['end_date']}`")
    lines.append(f"- Recomendacion final: **{report['recommendation']}**")
    lines.append("")
    lines.append("## Fases (Go/No-Go)")
    lines.append("")
    for phase in report["phases"]:
        lines.append(f"- {phase['fase']}: **{phase['decision']}**")
    lines.append("")
    lines.append("## Tabla Unica")
    lines.append("")
    lines.append("| Fase | Metrica | Valor actual | Umbral | Estado |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in report["table"]:
        lines.append(
            f"| {row['fase']} | {row['metrica']} | {row['valor_actual']} | {row['umbral']} | {row['estado']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _window_default(conn: sqlite3.Connection, start_date: Optional[str], end_date: Optional[str]) -> Tuple[str, str]:
    if start_date and end_date:
        return start_date, end_date
    row = conn.execute(
        """
        SELECT MIN(snapshot_date), MAX(snapshot_date)
        FROM prematch_value_signals
        """
    ).fetchone()
    db_min = str(row[0]) if row and row[0] else datetime.now(timezone.utc).date().isoformat()
    db_max = str(row[1]) if row and row[1] else datetime.now(timezone.utc).date().isoformat()
    return start_date or db_min, end_date or db_max


def main() -> int:
    args = _parse_args()

    with sqlite3.connect(args.db) as conn:
        start_date, end_date = _window_default(conn, args.start_date, args.end_date)

        metrics: Dict[str, Any] = {}
        metrics.update(compute_data_quality_metrics(conn, start_date=start_date, end_date=end_date))
        metrics.update(
            compute_offline_backtest_metrics(
                conn,
                start_date=start_date,
                end_date=end_date,
                min_edge=float(args.min_edge),
                min_ev=float(args.min_ev),
                min_odds=float(args.min_odds),
                max_odds=float(args.max_odds),
            )
        )
        metrics.update(compute_paper_metrics(conn, start_date=start_date, end_date=end_date))
        metrics.update(_compute_shadow_placeholder(conn))
        metrics.update(compute_live_metrics_from_legacy_bets(conn, start_date=start_date, end_date=end_date))
        metrics.update(
            compute_operational_metrics(
                conn,
                health_log_path=str(args.health_log),
                start_date=start_date,
                end_date=end_date,
            )
        )

    phases, table_rows = evaluate_phases(metrics)
    recommendation = final_recommendation(phases)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "window": {
            "start_date": start_date,
            "end_date": end_date,
        },
        "params": {
            "db": args.db,
            "health_log": args.health_log,
            "min_edge": float(args.min_edge),
            "min_ev": float(args.min_ev),
            "min_odds": float(args.min_odds),
            "max_odds": float(args.max_odds),
        },
        "metrics": metrics,
        "phases": phases,
        "table": table_rows,
        "recommendation": recommendation,
    }

    output_json = json.dumps(report, ensure_ascii=False, indent=2)
    print(output_json)

    if args.output_json:
        output_path = Path(args.output_json)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output_json + "\n", encoding="utf-8")

    if args.output_md:
        md_path = Path(args.output_md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown(report), encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
