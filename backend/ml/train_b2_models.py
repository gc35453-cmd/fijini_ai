from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from joblib import dump

from backend.ml.b2.constants import DEFAULT_LAST_N
from backend.ml.b2.dataset import build_b2_feature_dataset
from backend.ml.b2.training import train_all_markets
from backend.services.sqlite_path import normalize_sqlite_path

DEFAULT_ARTIFACT_DIR = "ml_model/artifacts/b2"
LEAGUE_NAME_TO_ID = {
    "bundesliga": 78,
}


def resolve_league_id(raw_value: Optional[str]) -> Optional[int]:
    if raw_value is None:
        return None
    text = str(raw_value).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    mapped = LEAGUE_NAME_TO_ID.get(text.lower())
    if mapped is None:
        raise ValueError(f"Unsupported league argument: {raw_value}")
    return int(mapped)


def ensure_existing_sqlite_db_path(db_path_raw: str) -> str:
    db_path = normalize_sqlite_path(db_path_raw)
    if db_path != ":memory:" and not os.path.exists(db_path):
        raise FileNotFoundError(
            f"Database path does not exist for B2 training. Refusing to create a new SQLite file: {db_path}"
        )
    return db_path


def open_readonly_sqlite(db_path: str) -> sqlite3.Connection:
    if str(db_path).strip() == ":memory:":
        return sqlite3.connect(":memory:")
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def _json_dump(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=True, indent=2, sort_keys=True)


def _persist_training_outputs(artifact_dir: str, manifest: Dict[str, Any]) -> Dict[str, Any]:
    target_dir = Path(artifact_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    output_manifest = dict(manifest)
    output_manifest["artifacts"] = {}

    for market_id, result in manifest["markets"].items():
        market_artifact_info: Dict[str, Any] = {
            "status": result["status"],
        }
        if result["status"] == "trained":
            bundle_path = target_dir / f"market_{market_id}_bundle.joblib"
            metadata_path = target_dir / f"market_{market_id}_metadata.json"
            dump(result["bundle"], str(bundle_path))
            _json_dump(metadata_path, result["metadata"])
            market_artifact_info["bundle_path"] = str(bundle_path)
            market_artifact_info["metadata_path"] = str(metadata_path)
        else:
            market_artifact_info["skip_reason"] = result.get("skip_reason", "UNKNOWN")
        output_manifest["artifacts"][str(market_id)] = market_artifact_info

    manifest_path = target_dir / "run_manifest.json"
    _json_dump(manifest_path, output_manifest)
    output_manifest["manifest_path"] = str(manifest_path)
    return output_manifest


def run_training(
    *,
    db_path_raw: str,
    artifact_dir: str,
    league: Optional[str],
    season: Optional[int],
    n_last: int,
    calibration: str,
    seed: int,
) -> Dict[str, Any]:
    if str(calibration) != "sigmoid":
        raise ValueError("Only calibration=sigmoid is supported.")
    if int(n_last) <= 0:
        raise ValueError("n_last must be > 0")

    db_path = ensure_existing_sqlite_db_path(db_path_raw)
    league_id = resolve_league_id(league)

    with open_readonly_sqlite(db_path) as conn:
        dataset = build_b2_feature_dataset(
            conn,
            last_n=int(n_last),
            league_id=league_id,
            season=season,
        )

    manifest = train_all_markets(
        dataset["rows"],
        seed=int(seed),
        calibration=str(calibration),
        excluded_kickoff_null_count=int(dataset["excluded_kickoff_null_count"]),
        excluded_kickoff_unparsable_count=int(dataset["excluded_kickoff_unparsable_count"]),
        last_n=int(n_last),
    )
    manifest["dataset"] = {
        "total_candidate_rows": int(dataset["total_candidate_rows"]),
        "used_rows": int(dataset["used_rows"]),
        "feature_names": list(dataset["feature_names"]),
    }
    manifest["params"]["db_path"] = str(db_path)
    manifest["params"]["league_id"] = league_id
    manifest["params"]["season"] = season
    manifest["params"]["artifact_dir"] = str(artifact_dir)

    persisted = _persist_training_outputs(artifact_dir, manifest)
    return persisted


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train calibrated B2 models from local fixtures_results data.")
    parser.add_argument("--db-path", default=os.getenv("DATABASE_PATH", "database/fijini.db"))
    parser.add_argument(
        "--artifact-dir",
        default=os.getenv("PAPERTRADE_B2_ARTIFACT_DIR", DEFAULT_ARTIFACT_DIR),
    )
    parser.add_argument("--league", default=None)
    parser.add_argument("--season", type=int, default=None)
    parser.add_argument("--n_last", type=int, default=DEFAULT_LAST_N)
    parser.add_argument("--calibration", default="sigmoid")
    parser.add_argument("--seed", type=int, default=42)
    return parser


def main() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args()
    out = run_training(
        db_path_raw=str(args.db_path),
        artifact_dir=str(args.artifact_dir),
        league=args.league,
        season=args.season,
        n_last=int(args.n_last),
        calibration=str(args.calibration),
        seed=int(args.seed),
    )

    print(
        "b2_training_summary "
        f"dataset_rows={out['dataset']['used_rows']} "
        f"excluded_kickoff_null={out['excluded_kickoff_null_count']} "
        f"excluded_kickoff_unparsable={out['excluded_kickoff_unparsable_count']}"
    )
    for market_id in sorted(out["markets"].keys(), key=int):
        result = out["markets"][market_id]
        artifact = out["artifacts"][market_id]
        if result["status"] == "trained":
            metrics = result["metadata"]["metrics"]
            split = result["metadata"]["split"]
            first_group = split["groups"][0] if split["groups"] else {}
            print(
                "market_summary "
                f"market_id={market_id} status=trained "
                f"rows_train={split['train_count']} rows_calibrate={split['calibrate_count']} rows_test={split['test_count']} "
                f"train_end={first_group.get('train_end')} calibrate_end={first_group.get('calibrate_end')} test_start={first_group.get('test_start')} "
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

