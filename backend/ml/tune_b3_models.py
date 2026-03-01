"""CLI for hyperparameter tuning of B3 models using Optuna.

Usage:
    .venv/bin/python -m backend.ml.tune_b3_models --db-path database/fijini.db
    .venv/bin/python -m backend.ml.tune_b3_models --n-trials 50 --market 1
    .venv/bin/python -m backend.ml.tune_b3_models --retrain  # tune + retrain with best params
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from backend.ml.b3.constants import DEFAULT_WINDOWS, TARGET_MARKET_IDS
from backend.ml.b3.dataset import build_b3_feature_dataset
from backend.ml.b3.hyperparam_search import run_search
from backend.ml.train_b3_models import (
    _load_stats_lookup,
    _parse_windows,
    ensure_existing_sqlite_db_path,
    open_readonly_sqlite,
    run_training,
)

DEFAULT_ARTIFACT_DIR = "ml_model/artifacts/b3"
DEFAULT_PARAMS_DIR = "ml_model/tuned_params"


def tune(
    *,
    db_path_raw: str,
    market_id: Optional[int],
    n_trials: int,
    seed: int,
    windows: Tuple[int, ...],
    league: Optional[str],
    season: Optional[int],
    params_dir: str,
) -> Dict[str, Any]:
    from backend.ml.train_b3_models import resolve_league_id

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

    rows = dataset["rows"]
    if not rows:
        return {"status": "skipped", "reason": "NO_DATA", "results": {}}

    markets = [market_id] if market_id is not None else list(TARGET_MARKET_IDS)
    results: Dict[str, Any] = {}

    os.makedirs(params_dir, exist_ok=True)

    for mid in markets:
        print(f"Tuning market_id={mid} with {n_trials} trials...")
        result = run_search(rows, market_id=mid, seed=seed, n_trials=n_trials)
        results[str(mid)] = result

        if result["status"] == "completed" and result["best_params"]:
            params_path = Path(params_dir) / f"best_params_market_{mid}.json"
            with open(params_path, "w") as f:
                json.dump(result["best_params"], f, indent=2)
            print(
                f"  market_id={mid} best_log_loss={result['best_value']:.6f} "
                f"trial={result['best_trial_number']} saved={params_path}"
            )
        else:
            print(f"  market_id={mid} status={result['status']} reason={result.get('reason')}")

    return {"status": "completed", "results": results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Tune B3 model hyperparameters with Optuna.")
    parser.add_argument("--db-path", default=os.getenv("DATABASE_PATH", "database/fijini.db"))
    parser.add_argument("--market", type=int, default=None, help="Single market ID to tune (default: all)")
    parser.add_argument("--n-trials", type=int, default=100, help="Number of Optuna trials per market")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--league", default=None)
    parser.add_argument("--season", type=int, default=None)
    parser.add_argument(
        "--windows",
        default=",".join(str(w) for w in DEFAULT_WINDOWS),
    )
    parser.add_argument(
        "--params-dir",
        default=os.getenv("PAPERTRADE_B3_PARAMS_DIR", DEFAULT_PARAMS_DIR),
    )
    parser.add_argument(
        "--artifact-dir",
        default=os.getenv("PAPERTRADE_B3_ARTIFACT_DIR", DEFAULT_ARTIFACT_DIR),
    )
    parser.add_argument(
        "--retrain",
        action="store_true",
        help="After tuning, retrain with best params and persist artifacts",
    )
    args = parser.parse_args()
    windows = _parse_windows(args.windows)

    tune_result = tune(
        db_path_raw=str(args.db_path),
        market_id=args.market,
        n_trials=int(args.n_trials),
        seed=int(args.seed),
        windows=windows,
        league=args.league,
        season=args.season,
        params_dir=str(args.params_dir),
    )

    if args.retrain and tune_result["status"] == "completed":
        # Merge best params from all markets.
        # For retrain, we use the best params from the first successfully tuned market
        # (params are shared across markets in XGBoost).
        merged_params: Dict[str, Any] = {}
        for mid_str, result in tune_result["results"].items():
            if result["status"] == "completed" and result["best_params"]:
                merged_params = dict(result["best_params"])
                break

        if merged_params:
            print(f"\nRetraining with best params: {merged_params}")
            out = run_training(
                db_path_raw=str(args.db_path),
                artifact_dir=str(args.artifact_dir),
                league=args.league,
                season=args.season,
                windows=windows,
                calibration="sigmoid",
                seed=int(args.seed),
                hyperparams=merged_params,
            )
            print(f"Retrain complete. Rows used: {out['dataset']['used_rows']}")
        else:
            print("No tuned params found — skipping retrain.")


if __name__ == "__main__":
    main()
