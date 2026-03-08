from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from joblib import dump

from backend.ml.b2.constants import DEFAULT_LAST_N
from backend.ml.b2.dataset import build_b2_feature_dataset
from backend.ml.b2.training import format_utc_z, train_all_markets
from backend.services.sqlite_path import normalize_sqlite_path

DEFAULT_ARTIFACT_DIR = "ml_model/artifacts/b2"
LEAGUE_NAME_TO_ID = {
    "bundesliga": 78,
    "premier league": 39,
    "la liga": 140,
    "serie a": 135,
    "eredivisie": 88,
}
CUTOFF_REF_KEYS = {"kickoff_utc", "fixture_id"}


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


def to_jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if type(value) in (str, int, float, bool) or value is None:
        return value
    if type(value) is dict:
        out: Dict[str, Any] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError(f"JSON object keys must be strings, got {type(key).__name__}")
            out[key] = to_jsonable(item)
        return out
    if type(value) in (list, tuple):
        return [to_jsonable(item) for item in value]
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _coerce_utc_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif type(value) is str:
        text = value.strip()
        if not text:
            raise ValueError("CutoffRef kickoff_utc must not be empty")
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    else:
        raise TypeError(f"CutoffRef kickoff_utc must be datetime or string, got {type(value).__name__}")
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _normalize_cutoff_ref(value: Any) -> Dict[str, Any] | None:
    if value is None:
        return None
    if type(value) is not dict:
        raise TypeError(f"CutoffRef must be dict or null, got {type(value).__name__}")
    keys = set(value.keys())
    if keys != CUTOFF_REF_KEYS:
        raise ValueError(f"CutoffRef must contain exactly keys {sorted(CUTOFF_REF_KEYS)}")
    fixture_id_raw = value["fixture_id"]
    if type(fixture_id_raw) is bool:
        raise TypeError("CutoffRef fixture_id must be an integer")
    kickoff_utc = format_utc_z(_coerce_utc_datetime(value["kickoff_utc"]))
    return {
        "kickoff_utc": kickoff_utc,
        "fixture_id": int(fixture_id_raw),
    }


def _normalize_class_counts(value: Any) -> Dict[str, int] | None:
    if value is None:
        return None
    if type(value) is not dict:
        raise TypeError(f"class_counts must be a dict or null, got {type(value).__name__}")
    out: Dict[str, int] = {}
    for key, raw in value.items():
        if type(key) is not str:
            raise TypeError(f"class_counts keys must be strings, got {type(key).__name__}")
        if type(raw) is bool:
            raise TypeError("class count values must be integers")
        out[str(key)] = int(raw)
    return out


def _coerce_int(value: Any, *, field_name: str, default: int | None = None) -> int:
    if value is None:
        if default is None:
            raise ValueError(f"{field_name} must not be null")
        return int(default)
    if type(value) is bool:
        raise TypeError(f"{field_name} must be an integer")
    return int(value)


def _normalize_split_summary(split: Any) -> Dict[str, Any]:
    if type(split) is not dict:
        raise TypeError("metadata.split must be a dict")

    n_train = _coerce_int(split.get("n_train", split.get("train_count")), field_name="n_train", default=0)
    n_calibrate = _coerce_int(split.get("n_calibrate", split.get("calibrate_count")), field_name="n_calibrate", default=0)
    n_test = _coerce_int(split.get("n_test", split.get("test_count")), field_name="n_test", default=0)
    n_rows_total = _coerce_int(
        split.get("n_rows_total", n_train + n_calibrate + n_test),
        field_name="n_rows_total",
        default=n_train + n_calibrate + n_test,
    )

    class_distribution = split.get("class_distribution") if type(split.get("class_distribution")) is dict else {}
    class_counts_train = _normalize_class_counts(split.get("class_counts_train", class_distribution.get("train")))
    class_counts_calibrate = _normalize_class_counts(split.get("class_counts_calibrate", class_distribution.get("calibrate")))
    class_counts_test = _normalize_class_counts(split.get("class_counts_test", class_distribution.get("test")))

    out: Dict[str, Any] = {
        "n_rows_total": int(n_rows_total),
        "n_train": int(n_train),
        "n_calibrate": int(n_calibrate),
        "n_test": int(n_test),
        "train_count": int(n_train),
        "calibrate_count": int(n_calibrate),
        "test_count": int(n_test),
        "train_end": _normalize_cutoff_ref(split.get("train_end")),
        "calibrate_end": _normalize_cutoff_ref(split.get("calibrate_end")),
        "test_start": _normalize_cutoff_ref(split.get("test_start")),
        "class_counts_train": class_counts_train,
        "class_counts_calibrate": class_counts_calibrate,
        "class_counts_test": class_counts_test,
        "class_distribution": {
            "train": class_counts_train,
            "calibrate": class_counts_calibrate,
            "test": class_counts_test,
        },
    }

    groups_out = []
    groups_raw = split.get("groups")
    if groups_raw is not None:
        if type(groups_raw) is not list:
            raise TypeError("split.groups must be a list")
        for group in groups_raw:
            if type(group) is not dict:
                raise TypeError("split.groups entries must be objects")
            g_train = _coerce_int(group.get("train_count"), field_name="group.train_count", default=0)
            g_calibrate = _coerce_int(group.get("calibrate_count"), field_name="group.calibrate_count", default=0)
            g_test = _coerce_int(group.get("test_count"), field_name="group.test_count", default=0)
            groups_out.append(
                {
                    "league_id": _coerce_int(group.get("league_id"), field_name="group.league_id", default=0),
                    "season": _coerce_int(group.get("season"), field_name="group.season", default=0),
                    "train_end": _normalize_cutoff_ref(group.get("train_end")),
                    "calibrate_end": _normalize_cutoff_ref(group.get("calibrate_end")),
                    "test_start": _normalize_cutoff_ref(group.get("test_start")),
                    "train_count": int(g_train),
                    "calibrate_count": int(g_calibrate),
                    "test_count": int(g_test),
                    "total_count": _coerce_int(
                        group.get("total_count", g_train + g_calibrate + g_test),
                        field_name="group.total_count",
                        default=g_train + g_calibrate + g_test,
                    ),
                }
            )
    out["groups"] = groups_out

    if out["train_end"] is None and groups_out:
        out["train_end"] = groups_out[0]["train_end"]
    if out["calibrate_end"] is None and groups_out:
        out["calibrate_end"] = groups_out[0]["calibrate_end"]
    if out["test_start"] is None and groups_out:
        out["test_start"] = groups_out[0]["test_start"]
    return out


def _normalize_metrics(metrics: Any) -> Dict[str, float]:
    if type(metrics) is not dict:
        raise TypeError("metadata.metrics must be a dict")
    out: Dict[str, float] = {}
    for key, value in metrics.items():
        if type(key) is not str:
            raise TypeError(f"metrics keys must be strings, got {type(key).__name__}")
        if type(value) is bool:
            raise TypeError(f"metrics['{key}'] must be numeric")
        out[key] = float(value)
    return out


def _normalize_market_metadata(metadata: Any) -> Dict[str, Any]:
    if type(metadata) is not dict:
        raise TypeError("market metadata must be a dict")
    out: Dict[str, Any] = {}
    for key, value in metadata.items():
        if key == "split":
            out[key] = _normalize_split_summary(value)
        elif key == "metrics":
            out[key] = _normalize_metrics(value)
        elif key in ("market_id", "seed", "last_n"):
            out[key] = _coerce_int(value, field_name=key, default=0)
        else:
            out[key] = to_jsonable(value)
    if "split" not in out:
        raise ValueError("market metadata must include split")
    return out


def _build_skipped_market_entry(result: Mapping[str, Any], *, skip_reason: str) -> Dict[str, Any]:
    metadata = result.get("metadata")
    split_raw = {}
    if type(metadata) is dict and type(metadata.get("split")) is dict:
        split_raw = metadata["split"]
    split = _normalize_split_summary(split_raw)
    return {
        "status": "skipped",
        "trained": False,
        "skip_reason": str(skip_reason),
        "n_rows_total": int(split["n_rows_total"]),
        "n_train": int(split["n_train"]),
        "n_calibrate": int(split["n_calibrate"]),
        "n_test": int(split["n_test"]),
        "class_counts_train": split["class_counts_train"],
        "class_counts_calibrate": split["class_counts_calibrate"],
        "class_counts_test": split["class_counts_test"],
        "train_end": split["train_end"],
        "calibrate_end": split["calibrate_end"],
        "test_start": split["test_start"],
    }


def _fsync_directory_best_effort(path: Path) -> None:
    # Directory fsync is not portable across all filesystems/platforms; ignore unsupported cases.
    try:
        dir_fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def _json_dump(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_payload = to_jsonable(payload)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            delete=False,
            prefix=f"{path.name}.",
            suffix=".tmp",
        ) as fh:
            tmp_path = str(fh.name)
            json.dump(
                safe_payload,
                fh,
                ensure_ascii=True,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, str(path))
        _fsync_directory_best_effort(path.parent)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _persist_training_outputs(artifact_dir: str, manifest: Dict[str, Any]) -> Dict[str, Any]:
    target_dir = Path(artifact_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    markets = manifest.get("markets")
    if type(markets) is not dict:
        raise TypeError("manifest.markets must be a dict")

    output_manifest: Dict[str, Any] = {
        "version": str(manifest.get("version", "")),
        "seed": _coerce_int(manifest.get("seed"), field_name="seed", default=0),
        "params": to_jsonable(dict(manifest.get("params") or {})),
        "excluded_kickoff_null_count": _coerce_int(
            manifest.get("excluded_kickoff_null_count"),
            field_name="excluded_kickoff_null_count",
            default=0,
        ),
        "excluded_kickoff_unparsable_count": _coerce_int(
            manifest.get("excluded_kickoff_unparsable_count"),
            field_name="excluded_kickoff_unparsable_count",
            default=0,
        ),
        "dataset": to_jsonable(dict(manifest.get("dataset") or {})),
        "markets": {},
        "artifacts": {},
    }

    for market_id, result_raw in markets.items():
        if type(result_raw) is not dict:
            raise TypeError(f"manifest.markets[{market_id}] must be a dict")
        result = dict(result_raw)
        market_key = str(market_id)
        status = str(result.get("status") or "skipped")
        artifact_info: Dict[str, Any] = {"status": status}

        if status == "trained":
            metadata = _normalize_market_metadata(result.get("metadata"))
            bundle = result.get("bundle")
            if bundle is None:
                raise ValueError(f"Missing trained bundle for market {market_key}")

            bundle_path = target_dir / f"market_{market_key}_bundle.joblib"
            metadata_path = target_dir / f"market_{market_key}_metadata.json"
            dump(bundle, str(bundle_path))
            _json_dump(metadata_path, metadata)

            split = metadata["split"]
            output_manifest["markets"][market_key] = {
                "status": "trained",
                "trained": True,
                "metadata": metadata,
                "bundle_path": str(bundle_path),
                "metadata_path": str(metadata_path),
                "n_rows_total": int(split["n_rows_total"]),
                "n_train": int(split["n_train"]),
                "n_calibrate": int(split["n_calibrate"]),
                "n_test": int(split["n_test"]),
                "class_counts_train": split["class_counts_train"],
                "class_counts_calibrate": split["class_counts_calibrate"],
                "class_counts_test": split["class_counts_test"],
                "train_end": split["train_end"],
                "calibrate_end": split["calibrate_end"],
                "test_start": split["test_start"],
            }
            artifact_info["bundle_path"] = str(bundle_path)
            artifact_info["metadata_path"] = str(metadata_path)
        else:
            skip_reason = str(result.get("skip_reason") or "UNKNOWN")
            artifact_info["skip_reason"] = skip_reason
            output_manifest["markets"][market_key] = _build_skipped_market_entry(result, skip_reason=skip_reason)

        output_manifest["artifacts"][market_key] = artifact_info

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
            print(
                "market_summary "
                f"market_id={market_id} status=trained "
                f"rows_train={split['n_train']} rows_calibrate={split['n_calibrate']} rows_test={split['n_test']} "
                f"train_end={split.get('train_end')} calibrate_end={split.get('calibrate_end')} test_start={split.get('test_start')} "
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
