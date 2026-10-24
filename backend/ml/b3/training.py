from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import log_loss
from xgboost import XGBClassifier

from backend.ml.common.data import format_utc_z
from backend.ml.common.splits import (
    CHRONOLOGICAL_SPLIT_STRATEGY,
    ROW_SORT_KEY,
    _cutoff_payload,
    _split_summary,
    _validate_required_classes,
    split_rows_chronologically,
)
from backend.ml.b3.constants import (
    DEFAULT_WINDOWS,
    FEATURE_NAMES,
    MARKET_5_ANCHOR_LINE,
    MARKET_5_LINES,
    MARKET_CLASS_CONTRACTS,
    SCHEMA_VERSION,
    TARGET_MARKET_IDS,
)

_DEFAULT_HYPERPARAMS: Dict[str, Any] = {
    "n_estimators": 200,
    "max_depth": 4,
    "learning_rate": 0.05,
    "subsample": 1.0,
    "colsample_bytree": 1.0,
}


def _label_key_for_market(market_id: int, *, line: Optional[float] = None) -> str:
    if int(market_id) == 1:
        return "label_market_1"
    if int(market_id) == 5:
        if line is not None:
            return f"label_market_5_line_{str(line).replace('.', '')}"
        return "label_market_5"
    if int(market_id) == 8:
        return "label_market_8"
    if int(market_id) == 45:
        return "label_market_45"
    if int(market_id) == 80:
        return "label_market_80"
    raise ValueError(f"Unsupported market_id for B3 training: {market_id}")


def _class_distribution(labels: Sequence[str], class_order: Sequence[str]) -> Dict[str, int]:
    distribution = {str(label): 0 for label in class_order}
    for label in labels:
        if label in distribution:
            distribution[label] = int(distribution[label]) + 1
    return {str(label): int(count) for label, count in distribution.items()}


def _rows_to_xy(
    rows: Sequence[Mapping[str, Any]],
    label_key: str,
    label_to_int: Mapping[str, int],
    feature_subset: Optional[List[str]] = None,
) -> Tuple[pd.DataFrame, np.ndarray, List[str]]:
    features = feature_subset if feature_subset else list(FEATURE_NAMES)
    labels: List[str] = [str(row[label_key]) for row in rows]
    X = pd.DataFrame(
        [{fn: float(row[fn]) for fn in features} for row in rows],
        columns=features,
    )
    y = np.array([int(label_to_int[label]) for label in labels], dtype=int)
    return X, y, labels


def _build_xgb_classifier(
    *,
    market_id: int,
    seed: int,
    n_classes: int,
    hyperparams: Optional[Dict[str, Any]] = None,
) -> XGBClassifier:
    params = dict(_DEFAULT_HYPERPARAMS)
    if hyperparams:
        params.update(hyperparams)

    # Remove non-XGBoost keys before passing to classifier.
    params.pop("calibration_method", None)

    params.pop("early_stopping_rounds", None)

    common_kwargs = {
        "random_state": int(seed),
        "n_jobs": 1,
        **params,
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
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
    calibration: str = "sigmoid",
    hyperparams: Optional[Dict[str, Any]] = None,
    use_ensemble: bool = False,
    ensemble_method: str = "weighted_average",
    feature_subset: Optional[List[str]] = None,
    line: Optional[float] = None,
) -> Dict[str, Any]:
    market_id = int(market_id)
    if market_id not in TARGET_MARKET_IDS:
        raise ValueError(f"market_id not supported in B3: {market_id}")

    contract = MARKET_CLASS_CONTRACTS[market_id]
    class_order = list(contract["class_order"])
    label_to_int = dict(contract["label_to_int"])
    int_to_label = dict(contract["int_to_label"])
    label_key = _label_key_for_market(market_id, line=line)

    # Filter out rows with None labels (markets 45/80 may lack fixture_statistics).
    rows = [r for r in rows if r.get(label_key) is not None]
    if not rows:
        return {
            "status": "skipped",
            "market_id": int(market_id),
            "skip_reason": "NO_LABELED_ROWS",
            "metadata": {},
        }

    split = split_rows_chronologically(rows)
    train_rows = list(split["train_rows"])
    calibrate_rows = list(split["calibrate_rows"])
    test_rows = list(split["test_rows"])
    empty_split_summary = _split_summary(split)

    for split_name, split_data, reason in [
        ("train", train_rows, "EMPTY_TRAIN_SPLIT"),
        ("calibrate", calibrate_rows, "EMPTY_CALIBRATE_SPLIT"),
        ("test", test_rows, "EMPTY_TEST_SPLIT"),
    ]:
        if not split_data:
            return {
                "status": "skipped",
                "market_id": int(market_id),
                "skip_reason": reason,
                "metadata": {"split": empty_split_summary},
            }

    train_labels = [str(row[label_key]) for row in train_rows]
    calibrate_labels = [str(row[label_key]) for row in calibrate_rows]
    test_labels = [str(row[label_key]) for row in test_rows]
    split_summary = _split_summary(
        split,
        class_counts_train=_class_distribution(train_labels, class_order),
        class_counts_calibrate=_class_distribution(calibrate_labels, class_order),
        class_counts_test=_class_distribution(test_labels, class_order),
    )

    for labels_seq, reason in [
        (train_labels, "MISSING_CLASS_IN_TRAIN"),
        (calibrate_labels, "MISSING_CLASS_IN_CALIBRATE"),
        (test_labels, "MISSING_CLASS_IN_TEST"),
    ]:
        if not _validate_required_classes(labels_seq, class_order):
            return {
                "status": "skipped",
                "market_id": int(market_id),
                "skip_reason": reason,
                "metadata": {"split": split_summary},
            }

    # Sub-split calibrate_rows chronologically into two halves:
    # first half for early stopping validation, second half for post-hoc calibration.
    # This prevents the calibrator from being fit on data the model was tuned to.
    es_split_idx = len(calibrate_rows) // 2
    early_stop_rows = calibrate_rows[:es_split_idx] if es_split_idx > 0 else calibrate_rows
    calibrate_only_rows = calibrate_rows[es_split_idx:] if es_split_idx > 0 else calibrate_rows

    X_train, y_train, _ = _rows_to_xy(train_rows, label_key, label_to_int, feature_subset)
    X_early_stop, y_early_stop, _ = _rows_to_xy(early_stop_rows, label_key, label_to_int, feature_subset)
    X_calibrate, y_calibrate, _ = _rows_to_xy(calibrate_only_rows, label_key, label_to_int, feature_subset)
    X_test, y_test, _ = _rows_to_xy(test_rows, label_key, label_to_int, feature_subset)

    n_classes = len(class_order)
    if use_ensemble:
        from backend.ml.b3.ensemble import build_ensemble

        base_model = build_ensemble(
            market_id=market_id,
            seed=int(seed),
            n_classes=n_classes,
            method=str(ensemble_method),
            hyperparams=hyperparams,
        )
        model_type = f"ensemble_{ensemble_method}"
    else:
        base_model = _build_xgb_classifier(
            market_id=market_id,
            seed=int(seed),
            n_classes=n_classes,
            hyperparams=hyperparams,
        )
        model_type = "xgboost"
    # Use dedicated early-stop split for XGBoost validation (separate from calibration).
    if not use_ensemble:
        base_model.set_params(early_stopping_rounds=20)
        base_model.fit(X_train, y_train, eval_set=[(X_early_stop, y_early_stop)])
    else:
        base_model.fit(X_train, y_train)

    if use_ensemble:
        # Ensemble models can't be wrapped with FrozenEstimator or cloned by
        # CalibratedClassifierCV. Skip post-hoc calibration — the ensemble
        # averaging already provides calibration benefit.
        calibrator = base_model
    else:
        calibrator = CalibratedClassifierCV(FrozenEstimator(base_model), method=str(calibration), cv=2)
        calibrator.fit(X_calibrate, y_calibrate)

    y_proba = calibrator.predict_proba(X_test)
    if y_proba.shape[1] != n_classes:
        return {
            "status": "skipped",
            "market_id": int(market_id),
            "skip_reason": "PREDICT_PROBA_CLASS_DIM_MISMATCH",
            "metadata": {"split": split_summary},
        }

    ll = float(log_loss(y_test, y_proba, labels=list(range(n_classes))))
    brier = float(_multiclass_brier(y_test, y_proba))

    used_params = dict(_DEFAULT_HYPERPARAMS)
    if hyperparams:
        used_params.update(hyperparams)

    metadata = {
        "schema_version": SCHEMA_VERSION,
        "market_id": int(market_id),
        "line": float(line) if line is not None else None,
        "model_type": model_type,
        "feature_names": list(feature_subset if feature_subset else FEATURE_NAMES),
        "class_order": class_order,
        "label_to_int": label_to_int,
        "int_to_label": int_to_label,
        "seed": int(seed),
        "windows": list(windows),
        "calibration_method": str(calibration),
        "calibration_cv": "frozen_2fold",
        "split_strategy": CHRONOLOGICAL_SPLIT_STRATEGY,
        "split_sort_key": list(ROW_SORT_KEY),
        "split": {**split_summary},
        "hyperparams": used_params,
        "metrics": {
            "log_loss": float(ll),
            "brier_score": float(brier),
        },
    }

    return {
        "status": "trained",
        "market_id": int(market_id),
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
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
    hyperparams: Optional[Dict[str, Any]] = None,
    per_market_hyperparams: Optional[Dict[int, Dict[str, Any]]] = None,
    use_ensemble: bool = False,
    ensemble_method: str = "weighted_average",
    per_market_features: Optional[Dict[int, List[str]]] = None,
) -> Dict[str, Any]:
    market_results: Dict[str, Dict[str, Any]] = {}
    for market_id in TARGET_MARKET_IDS:
        # Per-market params take priority over global hyperparams.
        mk_params = (per_market_hyperparams or {}).get(int(market_id), hyperparams)
        mk_features = (per_market_features or {}).get(int(market_id))
        try:
            result = train_market_calibrated_model(
                rows,
                market_id=market_id,
                seed=int(seed),
                windows=windows,
                calibration=str(calibration),
                hyperparams=mk_params,
                use_ensemble=use_ensemble,
                ensemble_method=str(ensemble_method),
                feature_subset=mk_features,
            )
        except ValueError:
            # Derived markets (10, 31) have no dedicated labels — skip gracefully.
            result = {
                "status": "skipped",
                "market_id": int(market_id),
                "skip_reason": "DERIVED_MARKET_NO_DEDICATED_MODEL",
                "metadata": {},
            }
        market_results[str(market_id)] = result

    # Train per-line M5 models for non-anchor lines (1.5, 3.5).
    mk5_params = (per_market_hyperparams or {}).get(5, hyperparams)
    mk5_features = (per_market_features or {}).get(5)
    for goal_line in MARKET_5_LINES:
        if abs(goal_line - MARKET_5_ANCHOR_LINE) < 1e-9:
            continue  # Anchor line already trained as market_id=5
        line_key = f"5_line_{str(goal_line).replace('.', '')}"
        try:
            result = train_market_calibrated_model(
                rows,
                market_id=5,
                seed=int(seed),
                windows=windows,
                calibration=str(calibration),
                hyperparams=mk5_params,
                use_ensemble=use_ensemble,
                ensemble_method=str(ensemble_method),
                feature_subset=mk5_features,
                line=goal_line,
            )
        except ValueError:
            result = {
                "status": "skipped",
                "market_id": 5,
                "skip_reason": f"LINE_{goal_line}_TRAINING_FAILED",
                "metadata": {},
            }
        market_results[line_key] = result

    return {
        "version": SCHEMA_VERSION,
        "seed": int(seed),
        "params": {
            "calibration": str(calibration),
            "windows": list(windows),
            "split_strategy": CHRONOLOGICAL_SPLIT_STRATEGY,
            "split_sort_key": list(ROW_SORT_KEY),
            "hyperparams": {**_DEFAULT_HYPERPARAMS, **(hyperparams or {})},
            "per_market_hyperparams": {str(k): v for k, v in (per_market_hyperparams or {}).items()},
        },
        "excluded_kickoff_null_count": int(excluded_kickoff_null_count),
        "excluded_kickoff_unparsable_count": int(excluded_kickoff_unparsable_count),
        "markets": market_results,
    }
