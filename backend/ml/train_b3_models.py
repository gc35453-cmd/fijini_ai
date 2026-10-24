from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.ml.b3.constants import DEFAULT_WINDOWS, TRAINING_LEAGUE_IDS
from backend.ml.b3.dataset import build_b3_feature_dataset
from backend.ml.b3.training import train_all_markets

# Shared training-CLI utilities (JSON normalization, persistence, etc.).
from backend.ml.common.training_io import (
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
    max_season: Optional[int] = None,
    windows: Tuple[int, ...],
    calibration: str,
    seed: int,
    use_ensemble: bool = False,
    ensemble_method: str = "weighted_average",
    hyperparams: Optional[Dict[str, Any]] = None,
    per_market_hyperparams: Optional[Dict[int, Dict[str, Any]]] = None,
    per_market_features: Optional[Dict[int, List[str]]] = None,
) -> Dict[str, Any]:
    if str(calibration) not in ("sigmoid", "isotonic"):
        raise ValueError(f"calibration must be 'sigmoid' or 'isotonic', got: {calibration}")

    db_path = ensure_existing_sqlite_db_path(db_path_raw)
    league_id = resolve_league_id(league)

    with open_readonly_sqlite(db_path) as conn:
        stats_lookup = _load_stats_lookup(conn)
        dataset = build_b3_feature_dataset(
            conn,
            windows=windows,
            league_id=league_id,
            season=season,
            max_season=max_season,
            stats_lookup=stats_lookup if stats_lookup else None,
            training_league_ids=TRAINING_LEAGUE_IDS,
        )

    manifest = train_all_markets(
        dataset["rows"],
        seed=int(seed),
        calibration=str(calibration),
        excluded_kickoff_null_count=int(dataset["excluded_kickoff_null_count"]),
        excluded_kickoff_unparsable_count=int(dataset["excluded_kickoff_unparsable_count"]),
        windows=windows,
        hyperparams=hyperparams,
        per_market_hyperparams=per_market_hyperparams,
        use_ensemble=use_ensemble,
        ensemble_method=str(ensemble_method),
        per_market_features=per_market_features,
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


def run_hybrid_training(
    *,
    db_path_raw: str,
    artifact_dir: str,
    league_ids: List[int],
    season: Optional[int],
    max_season: Optional[int] = None,
    windows: Tuple[int, ...],
    calibration: str,
    seed: int,
    use_ensemble: bool = False,
    ensemble_method: str = "weighted_average",
    hyperparams: Optional[Dict[str, Any]] = None,
    per_market_hyperparams: Optional[Dict[int, Dict[str, Any]]] = None,
    per_market_features: Optional[Dict[int, List[str]]] = None,
) -> Dict[str, Any]:
    """Train a base model on all leagues combined, then fine-tune per league.

    Saves:
      - ``b3_base`` — trained on all leagues
      - ``b3_league_{id}`` — fine-tuned per league (warm start from base)
    """
    db_path = ensure_existing_sqlite_db_path(db_path_raw)

    # Phase 1: Base model (all leagues combined)
    base_dir = os.path.join(artifact_dir, "b3_base")
    base_out = run_training(
        db_path_raw=db_path_raw,
        artifact_dir=base_dir,
        league=None,
        season=season,
        max_season=max_season,
        windows=windows,
        calibration=calibration,
        seed=seed,
        use_ensemble=use_ensemble,
        ensemble_method=ensemble_method,
        hyperparams=hyperparams,
        per_market_hyperparams=per_market_hyperparams,
        per_market_features=per_market_features,
    )

    # Phase 2: Fine-tune per league
    per_league: Dict[int, Dict[str, Any]] = {}
    for lid in league_ids:
        league_dir = os.path.join(artifact_dir, f"b3_league_{lid}")
        from backend.league_registry import LEAGUES
        league_name = LEAGUES.get(lid, {}).get("name")
        try:
            league_out = run_training(
                db_path_raw=db_path_raw,
                artifact_dir=league_dir,
                league=league_name,
                season=season,
                max_season=max_season,
                windows=windows,
                calibration=calibration,
                seed=seed,
                use_ensemble=use_ensemble,
                ensemble_method=ensemble_method,
                hyperparams=hyperparams,
                per_market_hyperparams=per_market_hyperparams,
                per_market_features=per_market_features,
            )
            per_league[lid] = league_out
        except Exception as exc:
            per_league[lid] = {"status": "failed", "error": str(exc)}

    return {
        "base": base_out,
        "per_league": per_league,
        "league_ids": league_ids,
    }


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train calibrated B3 models from local fixtures_results data.")
    parser.add_argument("--db-path", default=os.getenv("DATABASE_PATH", "database/avenor.db"))
    parser.add_argument(
        "--artifact-dir",
        default=os.getenv("PAPERTRADE_B3_ARTIFACT_DIR", DEFAULT_ARTIFACT_DIR),
    )
    parser.add_argument("--league", default=None)
    parser.add_argument("--season", type=int, default=None)
    parser.add_argument("--max-season", type=int, default=None, help="Maximum season to include in training data (for OOS evaluation)")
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
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Hybrid training: base model on all leagues + fine-tune per league",
    )
    parser.add_argument(
        "--leagues",
        default=None,
        help="Comma-separated league IDs for hybrid training (e.g. '78,39,140,135')",
    )
    parser.add_argument(
        "--use-tuned-params",
        action="store_true",
        help="Load per-market hyperparams from ml_model/tuned_params/best_params_market_*.json",
    )
    parser.add_argument(
        "--use-shap-features",
        action="store_true",
        help="Load per-market feature subsets from ml_model/shap_reports/ (top 90%% importance)",
    )
    return parser


def _print_training_summary(out: Dict[str, Any]) -> None:
    print(
        "b3_training_summary "
        f"dataset_rows={out['dataset']['used_rows']} "
        f"excluded_kickoff_null={out['excluded_kickoff_null_count']} "
        f"excluded_kickoff_unparsable={out['excluded_kickoff_unparsable_count']} "
        f"fixture_stats={'yes' if out['dataset'].get('fixture_statistics_available') else 'no'}"
    )
    for market_id in sorted(out["markets"].keys(), key=str):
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


def main() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args()
    windows = _parse_windows(args.windows)

    # Load Optuna-tuned per-market hyperparams if requested.
    per_market_hp: Optional[Dict[int, Dict[str, Any]]] = None
    if args.use_tuned_params:
        params_dir = Path("ml_model/tuned_params")
        per_market_hp = {}
        for mid in (1, 5, 8, 45, 80):
            p = params_dir / f"best_params_market_{mid}.json"
            if p.exists():
                with open(p) as f:
                    per_market_hp[mid] = json.load(f)
                print(f"  Loaded tuned params for market {mid}: {p}")
            else:
                print(f"  [WARN] No tuned params for market {mid} at {p}")

    # Load SHAP-based per-market feature subsets if requested.
    per_market_feat: Optional[Dict[int, List[str]]] = None
    if args.use_shap_features:
        from backend.ml.b3.feature_selection import load_shap_feature_subsets
        per_market_feat = load_shap_feature_subsets()
        for mid, feats in sorted(per_market_feat.items()):
            if feats:
                print(f"  Loaded SHAP feature subset for market {mid}: {len(feats)} features")

    if args.hybrid:
        if args.leagues:
            league_ids = [int(x.strip()) for x in args.leagues.split(",") if x.strip()]
        else:
            from backend.config import get_pipeline_league_ids
            league_ids = get_pipeline_league_ids()

        result = run_hybrid_training(
            db_path_raw=str(args.db_path),
            artifact_dir=str(args.artifact_dir),
            league_ids=league_ids,
            season=args.season,
            max_season=args.max_season,
            windows=windows,
            calibration=str(args.calibration),
            seed=int(args.seed),
            use_ensemble=bool(args.ensemble),
            ensemble_method=str(args.ensemble_method),
            per_market_hyperparams=per_market_hp,
            per_market_features=per_market_feat,
        )
        print(f"=== Base model (all leagues) ===")
        _print_training_summary(result["base"])
        for lid, league_out in result["per_league"].items():
            print(f"\n=== League {lid} fine-tune ===")
            if isinstance(league_out, dict) and "dataset" in league_out:
                _print_training_summary(league_out)
            else:
                print(f"  status={league_out.get('status', 'unknown')} error={league_out.get('error', '')}")
    else:
        out = run_training(
            db_path_raw=str(args.db_path),
            artifact_dir=str(args.artifact_dir),
            league=args.league,
            season=args.season,
            max_season=args.max_season,
            windows=windows,
            calibration=str(args.calibration),
            seed=int(args.seed),
            use_ensemble=bool(args.ensemble),
            ensemble_method=str(args.ensemble_method),
            per_market_hyperparams=per_market_hp,
            per_market_features=per_market_feat,
        )
        _print_training_summary(out)


if __name__ == "__main__":
    main()
