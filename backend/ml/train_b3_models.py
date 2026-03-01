from __future__ import annotations

import argparse
import os
import sqlite3
from typing import Any, Dict, Optional, Tuple

from backend.ml.b3.constants import DEFAULT_WINDOWS
from backend.ml.b3.dataset import build_b3_feature_dataset
from backend.ml.b3.training import train_all_markets

# Reuse CLI utilities from b2 (JSON normalization, persistence, etc.).
from backend.ml.train_b2_models import (
    _persist_training_outputs,
    ensure_existing_sqlite_db_path,
    open_readonly_sqlite,
    resolve_league_id,
)
from backend.services.sqlite_path import normalize_sqlite_path

DEFAULT_ARTIFACT_DIR = "ml_model/artifacts/b3"


def _load_stats_lookup(conn: sqlite3.Connection) -> Dict[Tuple[int, str], Dict[str, Any]]:
    """Load fixture_statistics into a lookup dict. Returns empty dict if table missing."""
    from backend.ml.b3.features import normalize_team_name

    prev_factory = conn.row_factory
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT fixture_id, team_name, shots_on_goal, total_shots, ball_possession, "
            "corner_kicks, yellow_cards, expected_goals, pass_accuracy "
            "FROM fixture_statistics"
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.row_factory = prev_factory

    lookup: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for row in rows:
        team_key = normalize_team_name(row["team_name"])
        lookup[(int(row["fixture_id"]), team_key)] = dict(row)
    return lookup


def _parse_windows(raw: str) -> Tuple[int, ...]:
    """Parse comma-separated window sizes from CLI argument."""
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    windows = []
    for p in parts:
        val = int(p)
        if val <= 0:
            raise ValueError(f"Window size must be > 0, got {val}")
        windows.append(val)
    if not windows:
        raise ValueError("At least one window size is required")
    return tuple(windows)


def run_training(
    *,
    db_path_raw: str,
    artifact_dir: str,
    league: Optional[str],
    season: Optional[int],
    windows: Tuple[int, ...],
    calibration: str,
    seed: int,
    use_ensemble: bool = False,
    ensemble_method: str = "weighted_average",
    hyperparams: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if str(calibration) != "sigmoid":
        raise ValueError("Only calibration=sigmoid is supported.")

    db_path = ensure_existing_sqlite_db_path(db_path_raw)
    league_id = resolve_league_id(league)

    with open_readonly_sqlite(db_path) as conn:
        stats_lookup = _load_stats_lookup(conn)
        dataset = build_b3_feature_dataset(
            conn,
            windows=windows,
            league_id=league_id,
            season=season,
            stats_lookup=stats_lookup if stats_lookup else None,
        )

    manifest = train_all_markets(
        dataset["rows"],
        seed=int(seed),
        calibration=str(calibration),
        excluded_kickoff_null_count=int(dataset["excluded_kickoff_null_count"]),
        excluded_kickoff_unparsable_count=int(dataset["excluded_kickoff_unparsable_count"]),
        windows=windows,
        hyperparams=hyperparams,
        use_ensemble=use_ensemble,
        ensemble_method=str(ensemble_method),
    )
    manifest["dataset"] = {
        "total_candidate_rows": int(dataset["total_candidate_rows"]),
        "used_rows": int(dataset["used_rows"]),
        "feature_names": list(dataset["feature_names"]),
        "fixture_statistics_available": bool(stats_lookup),
    }
    manifest["params"]["db_path"] = str(db_path)
    manifest["params"]["league_id"] = league_id
    manifest["params"]["season"] = season
    manifest["params"]["artifact_dir"] = str(artifact_dir)

    persisted = _persist_training_outputs(artifact_dir, manifest)
    return persisted


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train calibrated B3 models from local fixtures_results data.")
    parser.add_argument("--db-path", default=os.getenv("DATABASE_PATH", "database/fijini.db"))
    parser.add_argument(
        "--artifact-dir",
        default=os.getenv("PAPERTRADE_B3_ARTIFACT_DIR", DEFAULT_ARTIFACT_DIR),
    )
    parser.add_argument("--league", default=None)
    parser.add_argument("--season", type=int, default=None)
    parser.add_argument(
        "--windows",
        default=",".join(str(w) for w in DEFAULT_WINDOWS),
        help="Comma-separated rolling window sizes (default: 5,10)",
    )
    parser.add_argument("--calibration", default="sigmoid")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--ensemble",
        action="store_true",
        help="Use ensemble (XGBoost + LightGBM) instead of single XGBoost",
    )
    parser.add_argument(
        "--ensemble-method",
        default="weighted_average",
        choices=["weighted_average", "stacked"],
        help="Ensemble method (default: weighted_average)",
    )
    return parser


def main() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args()
    windows = _parse_windows(args.windows)

    out = run_training(
        db_path_raw=str(args.db_path),
        artifact_dir=str(args.artifact_dir),
        league=args.league,
        season=args.season,
        windows=windows,
        calibration=str(args.calibration),
        seed=int(args.seed),
        use_ensemble=bool(args.ensemble),
        ensemble_method=str(args.ensemble_method),
    )

    print(
        "b3_training_summary "
        f"dataset_rows={out['dataset']['used_rows']} "
        f"excluded_kickoff_null={out['excluded_kickoff_null_count']} "
        f"excluded_kickoff_unparsable={out['excluded_kickoff_unparsable_count']} "
        f"fixture_stats={'yes' if out['dataset'].get('fixture_statistics_available') else 'no'}"
    )
    for market_id in sorted(out["markets"].keys(), key=int):
        result = out["markets"][market_id]
        artifact = out["artifacts"][market_id]
        if result["status"] == "trained":
            metrics = result["metadata"]["metrics"]
            split = result["metadata"]["split"]
            print(
                "market_summary "
                f"market_id={market_id} status=trained "
                f"rows_train={split['n_train']} rows_calibrate={split['n_calibrate']} rows_test={split['n_test']} "
                f"log_loss={metrics['log_loss']:.6f} brier={metrics['brier_score']:.6f} "
                f"bundle_path={artifact.get('bundle_path')}"
            )
        else:
            print(
                "market_summary "
                f"market_id={market_id} status=skipped "
                f"reason={artifact.get('skip_reason')}"
            )


if __name__ == "__main__":
    main()
