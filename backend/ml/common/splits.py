from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import floor
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from backend.ml.common.data import format_utc_z

CHRONOLOGICAL_SPLIT_STRATEGY = "chronological_70_15_15_per_competition"
# Fractions ordered as (train, calibrate, test).
CHRONOLOGICAL_SPLIT_FRACTIONS = (0.70, 0.15, 0.15)
ROW_SORT_KEY = ("kickoff_utc_dt", "fixture_id")


@dataclass(frozen=True)
class GroupSplit:
    league_id: int
    season: int
    train_end: Dict[str, Any] | None
    calibrate_end: Dict[str, Any] | None
    test_start: Dict[str, Any] | None
    train_count: int
    calibrate_count: int
    test_count: int
    total_count: int


def _row_key(row: Mapping[str, Any]) -> Tuple[Any, Any]:
    return (row["kickoff_utc_dt"], int(row["fixture_id"]))


def _league_season_key(row: Mapping[str, Any]) -> Tuple[int, int]:
    return (int(float(row["league_id"])), int(float(row["season"])))


def _split_indices(n_rows: int) -> Tuple[int, int]:
    train_fraction, calibrate_fraction, _ = CHRONOLOGICAL_SPLIT_FRACTIONS
    if n_rows <= 0:
        return (0, 0)

    train_end_idx = int(floor(float(n_rows) * float(train_fraction)))
    calibrate_end_idx = int(floor(float(n_rows) * float(train_fraction + calibrate_fraction)))

    train_end_idx = max(0, min(int(train_end_idx), int(n_rows)))
    calibrate_end_idx = max(int(train_end_idx), min(int(calibrate_end_idx), int(n_rows)))

    if n_rows >= 3:
        # Keep all three splits non-empty when the dataset is large enough.
        train_end_idx = max(1, min(int(train_end_idx), int(n_rows) - 2))
        calibrate_end_idx = max(int(train_end_idx) + 1, min(int(calibrate_end_idx), int(n_rows) - 1))

    return (int(train_end_idx), int(calibrate_end_idx))


def _coerce_utc_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text:
            raise ValueError("kickoff_utc must not be empty")
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _cutoff_payload(row: Mapping[str, Any] | None) -> Dict[str, Any] | None:
    if row is None:
        return None
    kickoff_source = row.get("kickoff_utc_dt")
    if kickoff_source is None:
        kickoff_source = row.get("kickoff_utc")
    return {
        "kickoff_utc": format_utc_z(_coerce_utc_datetime(kickoff_source)),
        "fixture_id": int(row["fixture_id"]),
    }


def split_rows_chronologically(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    grouped: Dict[Tuple[int, int], List[Mapping[str, Any]]] = {}
    for row in rows:
        group_key = _league_season_key(row)
        grouped.setdefault(group_key, []).append(row)

    sorted_rows = sorted(list(rows), key=_row_key)
    train_end_idx, calibrate_end_idx = _split_indices(len(sorted_rows))
    train_rows: List[Mapping[str, Any]] = sorted_rows[:train_end_idx]
    calibrate_rows: List[Mapping[str, Any]] = sorted_rows[train_end_idx:calibrate_end_idx]
    test_rows: List[Mapping[str, Any]] = sorted_rows[calibrate_end_idx:]

    per_group_split_rows: Dict[Tuple[int, int], Dict[str, List[Mapping[str, Any]]]] = {
        key: {"train": [], "calibrate": [], "test": []}
        for key in grouped.keys()
    }

    for row in train_rows:
        per_group_split_rows[_league_season_key(row)]["train"].append(row)
    for row in calibrate_rows:
        per_group_split_rows[_league_season_key(row)]["calibrate"].append(row)
    for row in test_rows:
        per_group_split_rows[_league_season_key(row)]["test"].append(row)

    groups_meta: List[GroupSplit] = []
    for league_season in sorted(grouped.keys()):
        split_rows = per_group_split_rows.get(league_season, {})
        g_train = list(split_rows.get("train", []))
        g_calibrate = list(split_rows.get("calibrate", []))
        g_test = list(split_rows.get("test", []))
        n_rows = len(grouped.get(league_season, []))
        groups_meta.append(
            GroupSplit(
                league_id=int(league_season[0]),
                season=int(league_season[1]),
                train_end=_cutoff_payload(g_train[-1] if g_train else None),
                calibrate_end=_cutoff_payload(g_calibrate[-1] if g_calibrate else None),
                test_start=_cutoff_payload(g_test[0] if g_test else None),
                train_count=len(g_train),
                calibrate_count=len(g_calibrate),
                test_count=len(g_test),
                total_count=n_rows,
            )
        )

    return {
        "train_rows": train_rows,
        "calibrate_rows": calibrate_rows,
        "test_rows": test_rows,
        "groups": [group.__dict__ for group in groups_meta],
    }


def _split_summary(
    split: Mapping[str, Any],
    *,
    class_counts_train: Mapping[str, int] | None = None,
    class_counts_calibrate: Mapping[str, int] | None = None,
    class_counts_test: Mapping[str, int] | None = None,
) -> Dict[str, Any]:
    train_rows = list(split["train_rows"])
    calibrate_rows = list(split["calibrate_rows"])
    test_rows = list(split["test_rows"])
    out: Dict[str, Any] = {
        "n_rows_total": int(len(train_rows) + len(calibrate_rows) + len(test_rows)),
        "n_train": int(len(train_rows)),
        "n_calibrate": int(len(calibrate_rows)),
        "n_test": int(len(test_rows)),
        "train_count": int(len(train_rows)),
        "calibrate_count": int(len(calibrate_rows)),
        "test_count": int(len(test_rows)),
        "train_end": _cutoff_payload(train_rows[-1] if train_rows else None),
        "calibrate_end": _cutoff_payload(calibrate_rows[-1] if calibrate_rows else None),
        "test_start": _cutoff_payload(test_rows[0] if test_rows else None),
        "groups": list(split["groups"]),
        "class_counts_train": None if class_counts_train is None else {str(label): int(count) for label, count in class_counts_train.items()},
        "class_counts_calibrate": (
            None if class_counts_calibrate is None else {str(label): int(count) for label, count in class_counts_calibrate.items()}
        ),
        "class_counts_test": None if class_counts_test is None else {str(label): int(count) for label, count in class_counts_test.items()},
    }
    out["class_distribution"] = {
        "train": out["class_counts_train"],
        "calibrate": out["class_counts_calibrate"],
        "test": out["class_counts_test"],
    }
    return out


def _validate_required_classes(labels: Sequence[str], class_order: Sequence[str]) -> bool:
    present = set(labels)
    return all(label in present for label in class_order)
