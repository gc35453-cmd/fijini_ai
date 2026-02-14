from __future__ import annotations

from dataclasses import dataclass
from math import floor
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import log_loss
from xgboost import XGBClassifier

from backend.ml.b2.constants import FEATURE_NAMES, MARKET_CLASS_CONTRACTS, SCHEMA_VERSION, TARGET_MARKET_IDS

CHRONOLOGICAL_SPLIT_STRATEGY = "chronological_70_15_15_per_competition"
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


def _cutoff_payload(row: Mapping[str, Any] | None) -> Dict[str, Any] | None:
    if row is None:
        return None
    return {
        "kickoff_utc": str(row["kickoff_utc"]),
        "fixture_id": int(row["fixture_id"]),
    }


def split_rows_chronologically(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    grouped: Dict[Tuple[int, int], List[Mapping[str, Any]]] = {}
    for row in rows:
        group_key = (int(float(row["league_id"])), int(float(row["season"])))
        grouped.setdefault(group_key, []).append(row)

    train_rows: List[Mapping[str, Any]] = []
    calibrate_rows: List[Mapping[str, Any]] = []
    test_rows: List[Mapping[str, Any]] = []
    groups_meta: List[GroupSplit] = []

    for league_season in sorted(grouped.keys()):
        group_rows = sorted(grouped[league_season], key=_row_key)
        n_rows = len(group_rows)
        train_end_idx = int(floor(n_rows * 0.70))
        calibrate_end_idx = int(floor(n_rows * 0.85))

        g_train = group_rows[:train_end_idx]
        g_calibrate = group_rows[train_end_idx:calibrate_end_idx]
        g_test = group_rows[calibrate_end_idx:]

        train_rows.extend(g_train)
        calibrate_rows.extend(g_calibrate)
        test_rows.extend(g_test)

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


def _label_key_for_market(market_id: int) -> str:
    if int(market_id) == 1:
        return "label_market_1"
    if int(market_id) == 5:
        return "label_market_5"
    if int(market_id) == 8:
        return "label_market_8"
    raise ValueError(f"Unsupported market_id for B2 training: {market_id}")


def _class_distribution(labels: Sequence[str], class_order: Sequence[str]) -> Dict[str, int]:
    distribution = {label: 0 for label in class_order}
    for label in labels:
        if label in distribution:
            distribution[label] += 1
    return distribution


def _validate_required_classes(labels: Sequence[str], class_order: Sequence[str]) -> bool:
    present = set(labels)
    return all(label in present for label in class_order)


def _rows_to_xy(rows: Sequence[Mapping[str, Any]], label_key: str, label_to_int: Mapping[str, int]) -> Tuple[pd.DataFrame, np.ndarray, List[str]]:
    labels: List[str] = [str(row[label_key]) for row in rows]
    X = pd.DataFrame([{feature_name: float(row[feature_name]) for feature_name in FEATURE_NAMES} for row in rows], columns=FEATURE_NAMES)
    y = np.array([int(label_to_int[label]) for label in labels], dtype=int)
    return X, y, labels


def _build_xgb_classifier(*, market_id: int, seed: int, n_classes: int) -> XGBClassifier:
    common_kwargs = {
        "random_state": int(seed),
        "n_estimators": 200,
        "max_depth": 4,
        "learning_rate": 0.05,
        "subsample": 1.0,
        "colsample_bytree": 1.0,
        "n_jobs": 1,
        "nthread": 1,
    }
    if int(market_id) == 1:
        return XGBClassifier(
            objective="multi:softprob",
            num_class=int(n_classes),
            eval_metric="mlogloss",
            **common_kwargs,
        )
    return XGBClassifier(
        objective="binary:logistic",
        eval_metric="logloss",
        **common_kwargs,
    )


def _multiclass_brier(y_true: np.ndarray, y_proba: np.ndarray) -> float:
    n_classes = int(y_proba.shape[1])
    out: List[float] = []
    for class_idx in range(n_classes):
        y_bin = (y_true == class_idx).astype(float)
        err = y_proba[:, class_idx] - y_bin
        out.append(float(np.mean(np.square(err))))
    return float(np.mean(out))


def train_market_calibrated_model(
    rows: Sequence[Mapping[str, Any]],
    *,
    market_id: int,
    seed: int,
    last_n: int = 10,
    calibration: str = "sigmoid",
) -> Dict[str, Any]:
    market_id = int(market_id)
    if market_id not in TARGET_MARKET_IDS:
        raise ValueError(f"market_id not supported in B2: {market_id}")

    contract = MARKET_CLASS_CONTRACTS[market_id]
    class_order = list(contract["class_order"])
    label_to_int = dict(contract["label_to_int"])
    int_to_label = dict(contract["int_to_label"])
    label_key = _label_key_for_market(market_id)

    split = split_rows_chronologically(rows)
    train_rows = list(split["train_rows"])
    calibrate_rows = list(split["calibrate_rows"])
    test_rows = list(split["test_rows"])

    if not train_rows:
        return {"status": "skipped", "market_id": market_id, "skip_reason": "EMPTY_TRAIN_SPLIT", "metadata": {"split": split}}
    if not calibrate_rows:
        return {"status": "skipped", "market_id": market_id, "skip_reason": "EMPTY_CALIBRATE_SPLIT", "metadata": {"split": split}}
    if not test_rows:
        return {"status": "skipped", "market_id": market_id, "skip_reason": "EMPTY_TEST_SPLIT", "metadata": {"split": split}}

    train_labels = [str(row[label_key]) for row in train_rows]
    calibrate_labels = [str(row[label_key]) for row in calibrate_rows]
    test_labels = [str(row[label_key]) for row in test_rows]

    if not _validate_required_classes(train_labels, class_order):
        return {"status": "skipped", "market_id": market_id, "skip_reason": "MISSING_CLASS_IN_TRAIN", "metadata": {"split": split}}
    if not _validate_required_classes(calibrate_labels, class_order):
        return {"status": "skipped", "market_id": market_id, "skip_reason": "MISSING_CLASS_IN_CALIBRATE", "metadata": {"split": split}}
    if not _validate_required_classes(test_labels, class_order):
        return {"status": "skipped", "market_id": market_id, "skip_reason": "MISSING_CLASS_IN_TEST", "metadata": {"split": split}}

    X_train, y_train, _ = _rows_to_xy(train_rows, label_key, label_to_int)
    X_calibrate, y_calibrate, _ = _rows_to_xy(calibrate_rows, label_key, label_to_int)
    X_test, y_test, _ = _rows_to_xy(test_rows, label_key, label_to_int)

    n_classes = len(class_order)
    base_model = _build_xgb_classifier(
        market_id=market_id,
        seed=int(seed),
        n_classes=n_classes,
    )
    base_model.fit(X_train, y_train)

    calibrator = CalibratedClassifierCV(estimator=base_model, method=str(calibration), cv="prefit")
    calibrator.fit(X_calibrate, y_calibrate)

    y_proba = calibrator.predict_proba(X_test)
    if y_proba.shape[1] != n_classes:
        return {"status": "skipped", "market_id": market_id, "skip_reason": "PREDICT_PROBA_CLASS_DIM_MISMATCH", "metadata": {"split": split}}

    ll = float(log_loss(y_test, y_proba, labels=list(range(n_classes))))
    brier = _multiclass_brier(y_test, y_proba)

    metadata = {
        "schema_version": SCHEMA_VERSION,
        "market_id": market_id,
        "feature_names": list(FEATURE_NAMES),
        "class_order": class_order,
        "label_to_int": label_to_int,
        "int_to_label": int_to_label,
        "seed": int(seed),
        "last_n": int(last_n),
        "calibration_method": str(calibration),
        "calibration_cv": "prefit",
        "split_strategy": CHRONOLOGICAL_SPLIT_STRATEGY,
        "split_sort_key": list(ROW_SORT_KEY),
        "split": {
            "train_count": len(train_rows),
            "calibrate_count": len(calibrate_rows),
            "test_count": len(test_rows),
            "groups": split["groups"],
            "class_distribution": {
                "train": _class_distribution(train_labels, class_order),
                "calibrate": _class_distribution(calibrate_labels, class_order),
                "test": _class_distribution(test_labels, class_order),
            },
        },
        "metrics": {
            "log_loss": ll,
            "brier_score": brier,
        },
    }

    return {
        "status": "trained",
        "market_id": market_id,
        "metadata": metadata,
        "bundle": {
            "model": calibrator,
            "metadata": metadata,
        },
    }


def train_all_markets(
    rows: Sequence[Mapping[str, Any]],
    *,
    seed: int,
    calibration: str = "sigmoid",
    excluded_kickoff_null_count: int = 0,
    excluded_kickoff_unparsable_count: int = 0,
    last_n: int = 10,
) -> Dict[str, Any]:
    market_results: Dict[str, Dict[str, Any]] = {}
    for market_id in TARGET_MARKET_IDS:
        result = train_market_calibrated_model(
            rows,
            market_id=market_id,
            seed=int(seed),
            last_n=int(last_n),
            calibration=str(calibration),
        )
        market_results[str(market_id)] = result

    return {
        "version": SCHEMA_VERSION,
        "seed": int(seed),
        "params": {
            "calibration": str(calibration),
            "last_n": int(last_n),
            "split_strategy": CHRONOLOGICAL_SPLIT_STRATEGY,
            "split_sort_key": list(ROW_SORT_KEY),
        },
        "excluded_kickoff_null_count": int(excluded_kickoff_null_count),
        "excluded_kickoff_unparsable_count": int(excluded_kickoff_unparsable_count),
        "markets": market_results,
    }
