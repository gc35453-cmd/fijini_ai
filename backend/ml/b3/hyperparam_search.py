"""Bayesian hyperparameter optimization for B3 models using Optuna."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import log_loss

from backend.ml.b2.training import split_rows_chronologically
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
    }


def objective(
    trial: Any,
    *,
    train_rows: Sequence[Mapping[str, Any]],
    calibrate_rows: Sequence[Mapping[str, Any]],
    test_rows: Sequence[Mapping[str, Any]],
    market_id: int,
    seed: int,
) -> float:
    """Optuna objective: train with suggested params, return calibrated log-loss."""
    market_id = int(market_id)
    contract = MARKET_CLASS_CONTRACTS[market_id]
    class_order = list(contract["class_order"])
    label_to_int = dict(contract["label_to_int"])
    label_key = _label_key_for_market(market_id)
    n_classes = len(class_order)

    hyperparams = _suggest_hyperparams(trial)

    X_train, y_train, _ = _rows_to_xy(train_rows, label_key, label_to_int)
    X_calibrate, y_calibrate, _ = _rows_to_xy(calibrate_rows, label_key, label_to_int)
    X_test, y_test, _ = _rows_to_xy(test_rows, label_key, label_to_int)

    base_model = _build_xgb_classifier(
        market_id=market_id,
        seed=int(seed),
        n_classes=n_classes,
        hyperparams=hyperparams,
    )
    base_model.fit(X_train, y_train)

    calibrator = CalibratedClassifierCV(estimator=base_model, method="sigmoid", cv="prefit")
    calibrator.fit(X_calibrate, y_calibrate)

    y_proba = calibrator.predict_proba(X_test)
    if y_proba.shape[1] != n_classes:
        return float("inf")

    return float(log_loss(y_test, y_proba, labels=list(range(n_classes))))


def run_search(
    rows: Sequence[Mapping[str, Any]],
    *,
    market_id: int,
    seed: int = 42,
    n_trials: int = 100,
) -> Dict[str, Any]:
    """Run Optuna search for a single market. Returns best params and study summary."""
    import optuna

    market_id = int(market_id)
    contract = MARKET_CLASS_CONTRACTS[market_id]
    class_order = list(contract["class_order"])
    label_key = _label_key_for_market(market_id)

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
            }

    # Suppress Optuna's verbose output.
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    study = optuna.create_study(
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=int(seed)),
    )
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
        "best_value": float(best.value),
        "best_params": dict(best.params),
        "best_trial_number": int(best.number),
    }
