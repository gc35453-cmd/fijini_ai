#!/usr/bin/env python3
"""Generate SHAP feature importance report for trained B3 models.

Usage:
    .venv/bin/python scripts/shap_report_b3.py --db-path database/avenor.db
    .venv/bin/python scripts/shap_report_b3.py --output-dir ml_model/shap_reports/
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict

import pandas as pd

sys.path.insert(0, str(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from backend.ml.b3.constants import DEFAULT_WINDOWS, FEATURE_NAMES, TARGET_MARKET_IDS
from backend.ml.b3.dataset import build_b3_feature_dataset
from backend.ml.b3.feature_selection import generate_shap_report
from backend.ml.train_b3_models import (
    _load_stats_lookup,
    ensure_existing_sqlite_db_path,
    open_readonly_sqlite,
)
from backend.services.papertrade_b2_model_registry import clear_registry_cache, get_market_bundle


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Generate SHAP feature importance report for B3 models")
    ap.add_argument("--db-path", default=os.getenv("DATABASE_PATH", "database/avenor.db"))
    ap.add_argument("--output-dir", default="ml_model/shap_reports")
    ap.add_argument("--max-samples", type=int, default=500)
    return ap.parse_args()


def main() -> int:
    args = _parse_args()

    db_path = ensure_existing_sqlite_db_path(args.db_path)
    with open_readonly_sqlite(db_path) as conn:
        stats_lookup = _load_stats_lookup(conn)
        dataset = build_b3_feature_dataset(
            conn,
            windows=DEFAULT_WINDOWS,
            stats_lookup=stats_lookup if stats_lookup else None,
        )

    rows = dataset["rows"]
    if not rows:
        print("No data available for SHAP analysis")
        return 1

    X = pd.DataFrame(
        [{fn: float(row[fn]) for fn in FEATURE_NAMES} for row in rows],
        columns=FEATURE_NAMES,
    )

    print(f"Loaded {len(rows)} rows with {len(FEATURE_NAMES)} features")

    clear_registry_cache()
    for market_id in TARGET_MARKET_IDS:
        bundle, error = get_market_bundle(market_id)
        if bundle is None:
            print(f"Market {market_id}: no model found ({error}), skipping")
            continue

        model = bundle["model"]
        metadata = bundle["metadata"]
        model_features = list(metadata.get("feature_names") or FEATURE_NAMES)
        X_model = X[model_features] if set(model_features) <= set(X.columns) else X
        print(f"\nMarket {market_id}: computing SHAP values ({len(X_model.columns)} features)...")

        report = generate_shap_report(
            model, X_model,
            feature_names=model_features,
            market_id=market_id,
            output_dir=args.output_dir,
            max_samples=args.max_samples,
        )

        print(f"  Total features: {report['n_features']}")
        print(f"  Features needed for 90% importance: {report['top_90_pct_features']}")
        print(f"  Low-importance features (<0.001): {report['n_low_importance']}")
        print(f"  Top 10 features:")
        for r in report["rankings"][:10]:
            print(f"    {r['rank']:3d}. {r['feature']:40s} SHAP={r['mean_abs_shap']:.6f} cum={r['cumulative_pct']:.1f}%")

    print(f"\nReports saved to {args.output_dir}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
