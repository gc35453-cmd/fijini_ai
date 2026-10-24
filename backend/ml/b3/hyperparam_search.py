"""Bayesian hyperparameter optimization for B3 models using Optuna."""
from __future__ import annotations

import logging
from math import floor
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import log_loss

from backend.ml.common.splits import split_rows_chronologically
from backend.ml.b3.constants import (
    FEATURE_NAMES,
    MARKET_CLASS_CONTRACTS,
    TARGET_MARKET_IDS,
)
from backend.ml.b3.training import (
    _build_xgb_classifier,
    _label_key_for_market,
    _multiclass_brier,
    _rows_to_xy,
    _validate_required_classes,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Expanding-window temporal cross-validation.
# ---------------------------------------------------------------------------

def _row_sort_key(row: Mapping[str, Any]) -> Tuple[Any, Any]:
    return (row["kickoff_utc_dt"], int(row["fixture_id"]))


def expanding_window_splits(
    rows: Sequence[Mapping[str, Any]],
    *,
    n_folds: int = 3,
    min_train_fraction: float = 0.3,
    calibrate_fraction: float = 0.15,
) -> List[Tuple[List[Mapping[str, Any]], List[Mapping[str, Any]], List[Mapping[str, Any]]]]:
    """Generate expanding-window temporal splits for cross-validation.

    Each fold uses all data up to a cutoff for training, the next chunk
    for calibration, and the following chunk for testing. The training
    window expands with each fold.

    Returns list of (train_rows, calibrate_rows, test_rows) tuples.
    Returns empty list if insufficient data for requested folds.
    """
    sorted_rows = sorted(list(rows), key=_row_sort_key)
    n = len(sorted_rows)

    if n_folds < 1 or n < 10:
        return []

    # The test region spans from min_train_fraction + calibrate_fraction to 1.0.
    # We divide the test region into n_folds equal parts.
    test_start = min_train_fraction + calibrate_fraction
    if test_start >= 1.0:
        return []

    test_region_size = 1.0 - test_start
    fold_test_size = test_region_size / float(n_folds)

    if fold_test_size < 0.05:
        return []

    folds: List[Tuple[List[Mapping[str, Any]], List[Mapping[str, Any]], List[Mapping[str, Any]]]] = []

    for fold_idx in range(n_folds):
        # Test window for this fold.
        test_end_frac = test_start + fold_test_size * (fold_idx + 1)
        test_start_frac = test_start + fold_test_size * fold_idx

        # Calibrate window sits right before the test window.
        cal_start_frac = test_start_frac - calibrate_fraction

        # Train window: everything before calibration.
        train_end_frac = cal_start_frac

        # Enforce minimum training data (with floating-point tolerance).
        if train_end_frac < min_train_fraction - 1e-9:
            continue

        train_end_idx = max(1, int(floor(n * train_end_frac)))
        cal_start_idx = train_end_idx
        cal_end_idx = max(cal_start_idx + 1, int(floor(n * test_start_frac)))
        test_start_idx = cal_end_idx
        test_end_idx = max(test_start_idx + 1, min(n, int(floor(n * test_end_frac))))

        if fold_idx == n_folds - 1:
            test_end_idx = n

        train = sorted_rows[:train_end_idx]
        calibrate = sorted_rows[cal_start_idx:cal_end_idx]
        test = sorted_rows[test_start_idx:test_end_idx]

        if train and calibrate and test:
            folds.append((train, calibrate, test))

    return folds


def _suggest_hyperparams(trial: Any) -> Dict[str, Any]:
    """Suggest XGBoost hyperparameters for a single Optuna trial."""
    return {
        "n_estimators": trial.suggest_int("n_estimators", 100, 500, step=50),
        "max_depth": trial.suggest_int("max_depth", 3, 8),
        "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
        "subsample": trial.suggest_float("subsample", 0.6, 1.0),
        "colsample_bytree": trial.suggest_float("colsample_bytree", 0.5, 1.0),
        "min_child_weight": trial.suggest_int("min_child_weight", 1, 10),
        "reg_alpha": trial.suggest_float("reg_alpha", 1e-8, 10.0, log=True),
        "reg_lambda": trial.suggest_float("reg_lambda", 1e-8, 10.0, log=True),
        "calibration_method": trial.suggest_categorical("calibration_method", ["sigmoid", "isotonic"]),
    }


def _evaluate_single_fold(
    hyperparams: Dict[str, Any],
    *,
    train_rows: Sequence[Mapping[str, Any]],
    calibrate_rows: Sequence[Mapping[str, Any]],
    test_rows: Sequence[Mapping[str, Any]],
    market_id: int,
    seed: int,
) -> float:
    """Train, calibrate, and evaluate on a single fold. Returns log-loss."""
    contract = MARKET_CLASS_CONTRACTS[int(market_id)]
    class_order = list(contract["class_order"])
    label_to_int = dict(contract["label_to_int"])
    label_key = _label_key_for_market(int(market_id))
    n_classes = len(class_order)

    X_train, y_train, _ = _rows_to_xy(train_rows, label_key, label_to_int)
    X_calibrate, y_calibrate, _ = _rows_to_xy(calibrate_rows, label_key, label_to_int)
    X_test, y_test, _ = _rows_to_xy(test_rows, label_key, label_to_int)

    base_model = _build_xgb_classifier(
        market_id=int(market_id),
        seed=int(seed),
        n_classes=n_classes,
        hyperparams=hyperparams,
    )
    base_model.set_params(early_stopping_rounds=20)
    base_model.fit(X_train, y_train, eval_set=[(X_calibrate, y_calibrate)])

    calibration_method = str(hyperparams.get("calibration_method", "sigmoid"))
    calibrator = CalibratedClassifierCV(FrozenEstimator(base_model), method=calibration_method, cv=2)
    try:
        calibrator.fit(X_calibrate, y_calibrate)
    except ValueError:
        # Calibration set too small for 2-fold CV — fall back to uncalibrated.
        y_proba = base_model.predict_proba(X_test)
        if y_proba.shape[1] != n_classes:
            return float("inf")
        return float(log_loss(y_test, y_proba, labels=list(range(n_classes))))

    y_proba = calibrator.predict_proba(X_test)
    if y_proba.shape[1] != n_classes:
        return float("inf")

    return float(log_loss(y_test, y_proba, labels=list(range(n_classes))))


def objective(
    trial: Any,
    *,
    train_rows: Sequence[Mapping[str, Any]],
    calibrate_rows: Sequence[Mapping[str, Any]],
    test_rows: Sequence[Mapping[str, Any]],
    market_id: int,
    seed: int,
) -> float:
    """Optuna objective (single-fold): train with suggested params, return calibrated log-loss."""
    hyperparams = _suggest_hyperparams(trial)
    return _evaluate_single_fold(
        hyperparams,
        train_rows=train_rows,
        calibrate_rows=calibrate_rows,
        test_rows=test_rows,
        market_id=market_id,
        seed=seed,
    )


def objective_cv(
    trial: Any,
    *,
    splits: Sequence[Tuple[Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]]]],
    market_id: int,
    seed: int,
) -> float:
    """Optuna objective (multi-fold): return mean calibrated log-loss across folds."""
    hyperparams = _suggest_hyperparams(trial)
    fold_losses: List[float] = []
    for train_rows, calibrate_rows, test_rows in splits:
        loss = _evaluate_single_fold(
            hyperparams,
            train_rows=train_rows,
            calibrate_rows=calibrate_rows,
            test_rows=test_rows,
            market_id=market_id,
            seed=seed,
        )
        if loss == float("inf"):
            return float("inf")
        fold_losses.append(loss)
    if not fold_losses:
        return float("inf")
    return float(np.mean(fold_losses))


def run_search(
    rows: Sequence[Mapping[str, Any]],
    *,
    market_id: int,
    seed: int = 42,
    n_trials: int = 100,
    n_cv_folds: int = 1,
) -> Dict[str, Any]:
    """Run Optuna search for a single market. Returns best params and study summary.

    When ``n_cv_folds > 1``, uses expanding-window temporal cross-validation
    to evaluate each trial across multiple folds (more robust param selection).
    When ``n_cv_folds == 1`` (default), uses the standard single chronological split.
    """
    import optuna

    market_id = int(market_id)
    contract = MARKET_CLASS_CONTRACTS[market_id]
    class_order = list(contract["class_order"])
    label_key = _label_key_for_market(market_id)

    # Filter out rows with None labels (e.g. M45/M80 when fixture_statistics missing).
    rows = [r for r in rows if r.get(label_key) is not None]
    if not rows:
        return {
            "market_id": market_id,
            "status": "skipped",
            "reason": "NO_LABELED_ROWS",
            "best_params": None,
            "n_cv_folds": int(n_cv_folds),
        }

    use_cv = int(n_cv_folds) > 1

    if use_cv:
        splits = expanding_window_splits(rows, n_folds=int(n_cv_folds))
        if not splits:
            return {
                "market_id": market_id,
                "status": "skipped",
                "reason": "INSUFFICIENT_DATA_FOR_CV",
                "best_params": None,
                "n_cv_folds": int(n_cv_folds),
            }
        # Validate class presence in each fold.
        for fold_idx, (train, calibrate, test) in enumerate(splits):
            for label_set, reason in [
                ([str(r[label_key]) for r in train], f"MISSING_CLASS_IN_TRAIN_FOLD_{fold_idx}"),
                ([str(r[label_key]) for r in calibrate], f"MISSING_CLASS_IN_CALIBRATE_FOLD_{fold_idx}"),
                ([str(r[label_key]) for r in test], f"MISSING_CLASS_IN_TEST_FOLD_{fold_idx}"),
            ]:
                if not _validate_required_classes(label_set, class_order):
                    return {
                        "market_id": market_id,
                        "status": "skipped",
                        "reason": reason,
                        "best_params": None,
                        "n_cv_folds": int(n_cv_folds),
                    }
    else:
        split = split_rows_chronologically(rows)
        train_rows = list(split["train_rows"])
        calibrate_rows = list(split["calibrate_rows"])
        test_rows = list(split["test_rows"])

        if not train_rows or not calibrate_rows or not test_rows:
            return {
                "market_id": market_id,
                "status": "skipped",
                "reason": "INSUFFICIENT_DATA",
                "best_params": None,
                "n_cv_folds": 1,
            }

        for label_set, reason in [
            ([str(r[label_key]) for r in train_rows], "MISSING_CLASS_IN_TRAIN"),
            ([str(r[label_key]) for r in calibrate_rows], "MISSING_CLASS_IN_CALIBRATE"),
            ([str(r[label_key]) for r in test_rows], "MISSING_CLASS_IN_TEST"),
        ]:
            if not _validate_required_classes(label_set, class_order):
                return {
                    "market_id": market_id,
                    "status": "skipped",
                    "reason": reason,
                    "best_params": None,
                    "n_cv_folds": 1,
                }

    # Suppress Optuna's verbose output.
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    study = optuna.create_study(
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=int(seed)),
    )

    if use_cv:
        study.optimize(
            lambda trial: objective_cv(
                trial,
                splits=splits,
                market_id=market_id,
                seed=seed,
            ),
            n_trials=int(n_trials),
        )
    else:
        study.optimize(
            lambda trial: objective(
                trial,
                train_rows=train_rows,
                calibrate_rows=calibrate_rows,
                test_rows=test_rows,
                market_id=market_id,
                seed=seed,
            ),
            n_trials=int(n_trials),
        )

    best = study.best_trial
    return {
        "market_id": market_id,
        "status": "completed",
        "n_trials": len(study.trials),
        "n_cv_folds": int(n_cv_folds) if use_cv else 1,
        "best_value": float(best.value),
        "best_params": dict(best.params),
        "best_trial_number": int(best.number),
    }
