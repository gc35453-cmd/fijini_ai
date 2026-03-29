from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import logging
import os

import pandas as pd

from backend.ml.b2.constants import DEFAULT_LAST_N
from backend.ml.b2.dataset import build_runtime_feature_vector as build_b2_runtime_feature_vector
from backend.ml.b3.constants import (
    B3_V1_SCHEMA_VERSION,
    B3_V3_SCHEMA_VERSION,
    B3_V4_SCHEMA_VERSION,
    B3_V5_SCHEMA_VERSION,
    B3_V6_SCHEMA_VERSION,
    B3_V7_SCHEMA_VERSION,
    DEFAULT_WINDOWS as B3_DEFAULT_WINDOWS,
    MARKET_45_ANCHOR_LINE,
    MARKET_80_ANCHOR_LINE,
    SCHEMA_VERSION as B3_SCHEMA_VERSION,
)
from backend.ml.b3.dataset import build_runtime_feature_vector as build_b3_runtime_feature_vector
from backend.papertrade_scope import TARGET_MARKET_IDS
from backend.schemas import WarningReason
from backend.services.papertrade_b2_model_registry import get_market_bundle
from backend.services import recommendation_guardrails_metrics
from backend.devig import power_devig
from backend.utils import _to_utc_datetime

_logger = logging.getLogger(__name__)

# In-memory cache for loaded recalibrators (keyed by file path).
_RECALIBRATOR_CACHE: Dict[str, Any] = {}
_RECALIBRATOR_MISSING: set = set()  # Paths known to not exist.


def clear_recalibrator_cache() -> None:
    """Clear in-memory recalibrator cache so newly saved recalibrators are picked up."""
    _RECALIBRATOR_CACHE.clear()
    _RECALIBRATOR_MISSING.clear()


def _try_apply_recalibrator(
    model_probs: Dict[str, float],
    *,
    market_id: int,
    league_id: Optional[int],
) -> Dict[str, float]:
    """Apply a saved recalibrator if one exists for this league+market."""
    if not league_id or not model_probs:
        return model_probs
    artifact_dir = os.getenv("PAPERTRADE_B3_ARTIFACT_DIR", "ml_model/artifacts/b3")
    path = os.path.join(artifact_dir, f"recalibrator_league_{league_id}_market_{market_id}.joblib")
    if path in _RECALIBRATOR_MISSING:
        return model_probs
    if not os.path.isfile(path):
        _RECALIBRATOR_MISSING.add(path)
        return model_probs
    try:
        calibrator = _RECALIBRATOR_CACHE.get(path)
        if calibrator is None:
            import joblib
            calibrator = joblib.load(path)
            _RECALIBRATOR_CACHE[path] = calibrator
        recalibrated = {}
        for sel, prob in model_probs.items():
            raw = float(calibrator.predict([prob])[0])
            recalibrated[sel] = max(1e-9, min(1.0, raw))  # Clamp to valid range
        # Re-normalize to sum to 1.
        total = sum(recalibrated.values())
        if total > 1e-12:
            recalibrated = {k: v / total for k, v in recalibrated.items()}
        return recalibrated
    except Exception as exc:
        _logger.debug("Recalibrator load/apply failed for league=%s market=%s: %s", league_id, market_id, exc)
        return model_probs

REQUIRED_SELECTIONS_BY_MARKET: Dict[int, Tuple[str, ...]] = {
    1: ("home", "draw", "away"),
    5: ("over", "under"),
    8: ("yes", "no"),
    10: ("home_draw", "home_away", "draw_away"),
    31: ("home_cover", "away_cover"),
    45: ("over", "under"),
    80: ("over", "under"),
}
SELECTION_ORDER_BY_MARKET: Dict[int, Dict[str, int]] = {
    1: {"home": 0, "draw": 1, "away": 2},
    5: {"over": 0, "under": 1},
    8: {"yes": 0, "no": 1},
    10: {"home_draw": 0, "home_away": 1, "draw_away": 2},
    31: {"home_cover": 0, "away_cover": 1},
    45: {"over": 0, "under": 1},
    80: {"over": 0, "under": 1},
}
MODEL_ADJUSTMENTS: Dict[int, Dict[str, float]] = {
    1: {"home": 0.02, "draw": -0.01, "away": -0.01},
    5: {"over": 0.015, "under": -0.015},
    8: {"yes": 0.01, "no": -0.01},
    10: {"home_draw": 0.01, "home_away": 0.0, "draw_away": -0.01},
    31: {"home_cover": 0.01, "away_cover": -0.01},
    45: {"over": 0.01, "under": -0.01},
    80: {"over": 0.01, "under": -0.01},
}
# Markets that have dedicated B2/B3 ML models.
B2_MODEL_MARKET_IDS: Tuple[int, ...] = (1, 5, 8, 45, 80)
# Markets derived mathematically from Market 1 probabilities (no dedicated model).
DERIVED_FROM_MARKET_1: Tuple[int, ...] = (10,)
# Markets that use baseline bookmaker devig only (no ML model).
BASELINE_DEVIG_MARKET_IDS: Tuple[int, ...] = ()
MARKET_45_BASELINE_BOOKMAKER_ID = 4  # Pinnacle
MARKET_45_FALLBACK_REASON = "HEURISTIC_ONLY_MARKET_45"
DEFAULT_MAX_SNAPSHOT_AGE_MINUTES: int = 240

Market45BaselineProvider = Callable[
    [sqlite3.Connection, int, Optional[float], str],
    Tuple[Optional[Dict[str, float]], Optional[str]],
]


def _normalize_selection_key(value: Any) -> str:
    return str(value or "").strip().lower()


def _to_line(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _market_line_key(row: Mapping[str, Any]) -> Tuple[int, int, Optional[float], int, str]:
    return (
        int(row["fixture_id"]),
        int(row["market_id"]),
        _to_line(row.get("line")),
        int(row["bookmaker_id"]),
        str(row["source"]),
    )


def _is_better_selection_row(new_row: Mapping[str, Any], current_row: Mapping[str, Any]) -> bool:
    new_ts = str(new_row.get("captured_at_utc") or "")
    cur_ts = str(current_row.get("captured_at_utc") or "")
    if new_ts != cur_ts:
        return new_ts > cur_ts

    new_provider = str(new_row.get("provider_selection") or "")
    cur_provider = str(current_row.get("provider_selection") or "")
    if new_provider != cur_provider:
        return new_provider < cur_provider

    return int(new_row.get("id") or 0) < int(current_row.get("id") or 0)


def _pick_rows_by_selection(
    rows: Sequence[Mapping[str, Any]],
    required_keys: Iterable[str],
) -> Dict[str, Dict[str, Any]]:
    required = {_normalize_selection_key(k) for k in required_keys}
    chosen: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        sel = _normalize_selection_key(row.get("selection_key"))
        if sel not in required:
            continue

        payload = dict(row)
        payload["selection_key"] = sel
        existing = chosen.get(sel)
        if existing is None or _is_better_selection_row(payload, existing):
            chosen[sel] = payload

    return chosen


def _is_complete_selection_set(rows_by_selection: Mapping[str, Mapping[str, Any]], required_keys: Sequence[str]) -> bool:
    required = {_normalize_selection_key(k) for k in required_keys}
    return set(rows_by_selection.keys()) == required


def _implied_prob(odds: Any) -> Optional[float]:
    try:
        odd = float(odds)
    except (TypeError, ValueError):
        return None
    if odd <= 0:
        return None
    return 1.0 / odd


def _normalize_probabilities(raw_probs: Dict[str, float]) -> Dict[str, float]:
    floored = {k: max(1e-9, float(v)) for k, v in raw_probs.items()}
    total = sum(floored.values())
    if total <= 0:
        uniform = 1.0 / float(len(floored)) if floored else 0.0
        return {k: uniform for k in floored}
    return {k: v / total for k, v in floored.items()}


def _compute_heuristic_model_probs(market_id: int, devig_probs: Dict[str, float]) -> Dict[str, float]:
    adjustments = MODEL_ADJUSTMENTS.get(int(market_id), {})
    adjusted: Dict[str, float] = {}
    for selection_key, prob in devig_probs.items():
        adjusted[selection_key] = float(prob) + float(adjustments.get(selection_key, 0.0))
    return _normalize_probabilities(adjusted)


def _derive_double_chance_probs(match_winner_probs: Dict[str, float]) -> Dict[str, float]:
    """Derive Double Chance probabilities from Match Winner (Market 1) model output.

    P(home_draw) = P(home) + P(draw)
    P(home_away) = P(home) + P(away)
    P(draw_away) = P(draw) + P(away)
    """
    p_home = float(match_winner_probs.get("home", 0.0))
    p_draw = float(match_winner_probs.get("draw", 0.0))
    p_away = float(match_winner_probs.get("away", 0.0))
    return _normalize_probabilities({
        "home_draw": p_home + p_draw,
        "home_away": p_home + p_away,
        "draw_away": p_draw + p_away,
    })


def _derive_asian_handicap_probs(
    match_winner_probs: Dict[str, float],
    line: Optional[float],
) -> Dict[str, float]:
    """Derive Asian Handicap probabilities from Match Winner model output.

    Uses exp_decay_goal_diff-inspired approach: the model's home/away
    probabilities encode expected goal superiority. The handicap line
    shifts this expectation.
    """
    p_home = float(match_winner_probs.get("home", 0.0))
    p_draw = float(match_winner_probs.get("draw", 0.0))
    p_away = float(match_winner_probs.get("away", 0.0))

    if line is None:
        return {"home_cover": 0.5, "away_cover": 0.5}

    # Home strength proxy: P(home) - P(away) maps to expected goal diff
    strength_diff = p_home - p_away
    # Negative line means home is favored (must win by >line), positive means underdog
    # Adjust home cover probability based on line
    # At line=0, home_cover ~ P(home) + 0.5*P(draw)
    base_home_cover = p_home + 0.5 * p_draw
    # Each 0.5 goal of handicap shifts probability ~12-15%
    line_adjustment = float(line) * 0.13
    home_cover_prob = max(0.01, min(0.99, base_home_cover + line_adjustment))
    return _normalize_probabilities({
        "home_cover": home_cover_prob,
        "away_cover": 1.0 - home_cover_prob,
    })


def _reason_with_provenance(reason: str, *, model_source: str, fallback_reason: Optional[str] = None) -> str:
    if model_source in ("calibrated_b2", "calibrated_b3"):
        suffix = f"[model_source={model_source}]"
    elif model_source == "baseline_bookmaker_4":
        suffix = f"[model_source=baseline_bookmaker_4; bookmaker_id={int(MARKET_45_BASELINE_BOOKMAKER_ID)}]"
    else:
        suffix = f"[model_source=heuristic_fallback; fallback_reason={str(fallback_reason or 'UNKNOWN')}]"
    base = str(reason or "").strip()
    if not base:
        return suffix
    return f"{base} {suffix}"


def _binary_pair_probs(selection_a: str, selection_b: str, probs: Mapping[str, float]) -> Dict[str, float]:
    if selection_a not in probs or selection_b not in probs:
        return {}
    a = max(1e-9, float(probs[selection_a]))
    b = max(1e-9, float(probs[selection_b]))
    total = a + b
    if total <= 0:
        return {selection_a: 0.5, selection_b: 0.5}
    a_norm = a / total
    return {
        selection_a: a_norm,
        selection_b: 1.0 - a_norm,
    }


def _decode_model_probs(
    market_id: int,
    *,
    class_order: Sequence[str],
    raw_proba: Sequence[float],
) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for idx, class_name in enumerate(class_order):
        if idx >= len(raw_proba):
            return {}
        out[str(class_name)] = float(raw_proba[idx])

    if int(market_id) == 1:
        required = ("home", "draw", "away")
        if any(key not in out for key in required):
            return {}
        return _normalize_probabilities({key: float(out[key]) for key in required})
    if int(market_id) in (5, 45, 80):
        return _binary_pair_probs("over", "under", out)
    if int(market_id) == 8:
        return _binary_pair_probs("yes", "no", out)
    return {}


def _resolve_fixture_league_id(conn: sqlite3.Connection, fixture_id: int) -> Optional[int]:
    """Resolve league_id for a fixture from fixtures_results."""
    try:
        row = conn.execute(
            "SELECT league_id FROM fixtures_results WHERE fixture_id = ? LIMIT 1",
            (int(fixture_id),),
        ).fetchone()
        return int(row[0]) if row else None
    except (sqlite3.OperationalError, TypeError, ValueError):
        return None


def predict_b2_market_probs(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    market_id: int,
    line: Optional[float] = None,
) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
    league_id = _resolve_fixture_league_id(conn, fixture_id)
    bundle, registry_error = get_market_bundle(int(market_id), league_id=league_id, line=line)
    if bundle is None:
        return None, str(registry_error or "B2_MODEL_NOT_FOUND")

    metadata = bundle["metadata"]
    model = bundle["model"]
    feature_names = list(metadata.get("feature_names") or [])
    class_order = list(metadata.get("class_order") or [])
    schema_version = str(metadata.get("schema_version", ""))

    try:
        if schema_version in (B3_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION):
            windows = tuple(metadata.get("windows") or B3_DEFAULT_WINDOWS)
            feature_vector = build_b3_runtime_feature_vector(
                conn,
                fixture_id=int(fixture_id),
                windows=windows,
            )
        else:
            last_n = int(metadata.get("last_n") or DEFAULT_LAST_N)
            feature_vector = build_b2_runtime_feature_vector(
                conn,
                fixture_id=int(fixture_id),
                last_n=int(last_n),
            )
    except sqlite3.OperationalError:
        return {}, "B2_FEATURE_VECTOR_UNAVAILABLE"
    except Exception:
        return {}, "B2_FEATURE_VECTOR_BUILD_FAILED"
    if feature_vector is None:
        return {}, "B2_FEATURE_VECTOR_UNAVAILABLE"

    try:
        X = pd.DataFrame(
            [{feature_name: float(feature_vector[feature_name]) for feature_name in feature_names}],
            columns=feature_names,
        )
        raw_proba = model.predict_proba(X)
    except Exception:
        return None, "B2_PREDICT_FAILED"

    if len(raw_proba) != 1:
        return None, "B2_PROBA_INVALID"
    decoded = _decode_model_probs(
        int(market_id),
        class_order=class_order,
        raw_proba=list(raw_proba[0]),
    )
    if not decoded:
        return None, "B2_PROBA_INVALID"
    return decoded, None


def _predict_market_45_probs_from_baseline(
    conn: sqlite3.Connection,
    fixture_id: int,
    line: Optional[float],
    source: str,
) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
    # TODO(stage-b-market-45-baseline): load normalized over/under probabilities
    # from bookmaker_id=4 (Pinnacle) via a dedicated baseline endpoint/CLI.
    # Keep /papertrade/sync-odds execution-bookmaker enforcement unchanged (bookmaker_id=11).
    return None, MARKET_45_FALLBACK_REASON


def _decision_and_reason(*, ev: Optional[float], model_prob: Optional[float], min_prob: float) -> Tuple[bool, str]:
    if ev is None or model_prob is None:
        return False, "reject: insufficient data to compute EV/model_prob"

    ev_ok = float(ev) > 0.0
    prob_ok = float(model_prob) >= float(min_prob)

    if ev_ok and prob_ok:
        return True, f"recommend: EV>0 ({ev:.4f}) and model_prob>={min_prob:.2f} ({model_prob:.4f})"
    if not ev_ok and not prob_ok:
        return False, f"reject: EV<=0 ({ev:.4f}) and model_prob<{min_prob:.2f} ({model_prob:.4f})"
    if not ev_ok:
        return False, f"reject: EV<=0 ({ev:.4f})"
    return False, f"reject: model_prob<{min_prob:.2f} ({model_prob:.4f})"


def _selection_rank(market_id: int, selection_key: str) -> int:
    return SELECTION_ORDER_BY_MARKET.get(int(market_id), {}).get(selection_key, 999)


def _line_sort_key(line: Optional[float]) -> Tuple[int, float]:
    if line is None:
        return (0, 0.0)
    return (1, float(line))




def _filter_rows_by_snapshot_freshness(
    rows: Sequence[Dict[str, Any]],
    *,
    max_snapshot_age_minutes: int,
) -> List[Dict[str, Any]]:
    if not rows:
        return []

    max_age_minutes = int(max_snapshot_age_minutes)
    if max_age_minutes < 0:
        return []

    latest_snapshot_utc: Optional[datetime] = None
    parsed_timestamps: List[Optional[datetime]] = []
    invalid_captured_at = 0
    for row in rows:
        captured_at_utc = _to_utc_datetime(row.get("captured_at_utc"))
        parsed_timestamps.append(captured_at_utc)
        if captured_at_utc is None:
            invalid_captured_at += 1
            continue
        if latest_snapshot_utc is None or captured_at_utc > latest_snapshot_utc:
            latest_snapshot_utc = captured_at_utc

    if invalid_captured_at > 0:
        recommendation_guardrails_metrics.increment(
            "value_report_skip_invalid_captured_at",
            invalid_captured_at,
        )

    if latest_snapshot_utc is None:
        return []

    freshness_cutoff = latest_snapshot_utc - timedelta(minutes=max_age_minutes)
    filtered: List[Dict[str, Any]] = []
    stale_rows = 0
    for row, captured_at_utc in zip(rows, parsed_timestamps):
        if captured_at_utc is None:
            continue
        if captured_at_utc < freshness_cutoff:
            stale_rows += 1
            continue
        filtered.append(row)

    if stale_rows > 0:
        recommendation_guardrails_metrics.increment(
            "value_report_skip_stale_snapshot",
            stale_rows,
        )

    return filtered


def _load_latest_rows(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    bookmaker_id: int,
    source: str,
    max_snapshot_age_minutes: int,
) -> List[Dict[str, Any]]:
    target_market_ids = tuple(int(market_id) for market_id in TARGET_MARKET_IDS)
    if not target_market_ids:
        return []
    market_placeholders = ", ".join("?" for _ in target_market_ids)

    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        WITH filtered AS (
            SELECT
                id,
                fixture_id,
                market_id,
                line,
                selection_key,
                provider_selection,
                bookmaker_id,
                odds,
                captured_at_utc,
                source,
                is_closing
            FROM odds_snapshots
            WHERE fixture_id = ?
              AND bookmaker_id = ?
              AND source = ?
              AND market_id IN ({market_placeholders})
              AND (market_id <> 5 OR (line IS NOT NULL AND line IN (1.5, 2.5, 3.5)))
        ),
        latest AS (
            SELECT
                id,
                fixture_id,
                market_id,
                line,
                selection_key,
                provider_selection,
                bookmaker_id,
                odds,
                captured_at_utc,
                source,
                is_closing,
                ROW_NUMBER() OVER (
                    PARTITION BY
                        fixture_id,
                        market_id,
                        line,
                        selection_key,
                        provider_selection,
                        bookmaker_id,
                        source,
                        is_closing
                    ORDER BY captured_at_utc DESC, id DESC
                ) AS rn
            FROM filtered
        )
        SELECT
            id,
            fixture_id,
            market_id,
            line,
            selection_key,
            provider_selection,
            bookmaker_id,
            odds,
            captured_at_utc,
            source,
            is_closing
        FROM latest
        WHERE rn = 1
        ORDER BY
            market_id ASC,
            line ASC,
            selection_key ASC,
            provider_selection ASC,
            is_closing ASC
        """,
        (
            int(fixture_id),
            int(bookmaker_id),
            str(source),
            *target_market_ids,
        ),
    ).fetchall()
    conn.row_factory = prev_factory

    out: List[Dict[str, Any]] = []
    for row in rows:
        payload = dict(row)
        payload["selection_key"] = _normalize_selection_key(payload.get("selection_key"))
        payload["line"] = _to_line(payload.get("line"))
        payload["is_closing"] = int(payload.get("is_closing") or 0)
        out.append(payload)
    return _filter_rows_by_snapshot_freshness(
        out,
        max_snapshot_age_minutes=max_snapshot_age_minutes,
    )


def build_value_report(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    bookmaker_id: int,
    source: str,
    prefer_is_closing: bool,
    min_prob: float,
    market_45_baseline_provider: Optional[Market45BaselineProvider] = None,
    max_snapshot_age_minutes: int = DEFAULT_MAX_SNAPSHOT_AGE_MINUTES,
) -> Dict[str, Any]:
    rows = _load_latest_rows(
        conn,
        fixture_id=int(fixture_id),
        bookmaker_id=int(bookmaker_id),
        source=str(source),
        max_snapshot_age_minutes=int(max_snapshot_age_minutes),
    )

    # Cache league_id lookups within this request to avoid redundant queries.
    _lid_cache: Dict[int, Optional[int]] = {}

    def _cached_league_id(fid: int) -> Optional[int]:
        if fid not in _lid_cache:
            _lid_cache[fid] = _resolve_fixture_league_id(conn, fid)
        return _lid_cache[fid]

    grouped_rows: Dict[Tuple[int, int, Optional[float], int, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped_rows[_market_line_key(row)].append(row)

    warnings: List[Dict[str, Any]] = []
    chosen_market_lines: Dict[Tuple[int, int, Optional[float], int, str], List[Dict[str, Any]]] = {}

    for key in sorted(grouped_rows.keys(), key=lambda x: (x[1], _line_sort_key(x[2]), x[0], x[3], x[4])):
        market_rows = grouped_rows[key]
        market_id = int(key[1])
        required_keys = REQUIRED_SELECTIONS_BY_MARKET.get(market_id)
        if not required_keys:
            continue

        closing_rows = [r for r in market_rows if int(r.get("is_closing") or 0) == 1]
        non_closing_rows = [r for r in market_rows if int(r.get("is_closing") or 0) == 0]

        closing_by_selection = _pick_rows_by_selection(closing_rows, required_keys)
        non_closing_by_selection = _pick_rows_by_selection(non_closing_rows, required_keys)

        closing_complete = _is_complete_selection_set(closing_by_selection, required_keys)
        non_closing_complete = _is_complete_selection_set(non_closing_by_selection, required_keys)

        chosen: Optional[Dict[str, Dict[str, Any]]] = None
        if prefer_is_closing:
            if closing_complete:
                chosen = closing_by_selection
            elif non_closing_complete:
                chosen = non_closing_by_selection
        else:
            if non_closing_complete:
                chosen = non_closing_by_selection

        if chosen is None:
            warnings.append(
                {
                    "fixture_id": int(key[0]),
                    "market_id": int(key[1]),
                    "line": key[2],
                    "reason": WarningReason.INCOMPLETE_MARKET_LINE,
                    "required_selection_count": len(required_keys),
                    "closing_selection_count": len(closing_by_selection),
                    "non_closing_selection_count": len(non_closing_by_selection),
                }
            )
            continue

        chosen_market_lines[key] = [
            chosen[selection_key]
            for selection_key in required_keys
            if selection_key in chosen
        ]

    items: List[Dict[str, Any]] = []
    chosen_closing_flags: List[int] = []

    for key in sorted(chosen_market_lines.keys(), key=lambda x: (x[1], _line_sort_key(x[2]), x[0], x[3], x[4])):
        market_line_rows = list(chosen_market_lines[key])

        implied_by_selection: Dict[str, float] = {}
        for row in market_line_rows:
            implied = _implied_prob(row.get("odds"))
            if implied is None:
                continue
            implied_by_selection[str(row["selection_key"])] = implied

        overround: Optional[float] = None
        if len(implied_by_selection) == len(market_line_rows):
            overround = float(sum(implied_by_selection.values()))

        devig_by_selection: Dict[str, float] = {}
        if overround is not None and overround > 0:
            devig_by_selection = power_devig(implied_by_selection)

        market_id = int(key[1])
        heuristic_probs = _compute_heuristic_model_probs(market_id, devig_by_selection) if devig_by_selection else {}
        model_probs: Dict[str, float] = {}
        model_source = "heuristic_fallback"
        fallback_reason = "B2_MODEL_NOT_FOUND"

        if market_id in B2_MODEL_MARKET_IDS:
            # For O/U markets with anchor lines, only use ML model for the anchor line.
            # Non-anchor lines (e.g., corners 10.5 when anchor is 9.5) use heuristic.
            # Exception: M5 has per-line models (1.5, 2.5, 3.5) — always try ML.
            _is_non_anchor = False
            if market_id == 45 and key[2] is not None:
                _is_non_anchor = abs(float(key[2]) - MARKET_45_ANCHOR_LINE) > 1e-9
            elif market_id == 80 and key[2] is not None:
                _is_non_anchor = abs(float(key[2]) - MARKET_80_ANCHOR_LINE) > 1e-9

            # For M5, pass line to load per-line model (falls back to anchor model).
            _m5_line = float(key[2]) if market_id == 5 and key[2] is not None else None

            if _is_non_anchor:
                predicted_probs, prediction_error = None, f"NON_ANCHOR_LINE_{key[2]}"
            else:
                predicted_probs, prediction_error = predict_b2_market_probs(
                    conn,
                    fixture_id=int(key[0]),
                    market_id=market_id,
                    line=_m5_line,
                )
            if prediction_error is not None:
                model_probs = heuristic_probs
                model_source = "heuristic_fallback"
                fallback_reason = str(prediction_error or "B2_MODEL_NOT_FOUND")
            else:
                model_probs = dict(predicted_probs or {})
                # Apply online recalibration if available.
                _fix_league_id = _cached_league_id(int(key[0]))
                model_probs = _try_apply_recalibrator(model_probs, market_id=market_id, league_id=_fix_league_id)
                # Determine provenance from loaded model version.
                _bundle, _ = get_market_bundle(market_id, league_id=_fix_league_id)
                _sv = str((_bundle or {}).get("metadata", {}).get("schema_version", ""))
                model_source = "calibrated_b3" if _sv in (B3_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION) else "calibrated_b2"
                fallback_reason = None
        elif market_id in DERIVED_FROM_MARKET_1:
            # Double Chance: derive from Market 1 model probabilities.
            m1_probs, m1_error = predict_b2_market_probs(
                conn, fixture_id=int(key[0]), market_id=1,
            )
            if m1_error is not None:
                model_probs = heuristic_probs
                model_source = "heuristic_fallback"
                fallback_reason = f"MARKET_1_UNAVAILABLE: {m1_error}"
            else:
                _fix_league_id = _cached_league_id(int(key[0]))
                m1_calibrated = _try_apply_recalibrator(
                    dict(m1_probs or {}), market_id=1, league_id=_fix_league_id,
                )
                model_probs = _derive_double_chance_probs(m1_calibrated)
                model_source = "derived_from_market_1"
                fallback_reason = None
        elif market_id == 31:
            # Asian Handicap: derive from Market 1 + handicap line.
            m1_probs, m1_error = predict_b2_market_probs(
                conn, fixture_id=int(key[0]), market_id=1,
            )
            if m1_error is not None:
                model_probs = heuristic_probs
                model_source = "heuristic_fallback"
                fallback_reason = f"MARKET_1_UNAVAILABLE: {m1_error}"
            else:
                _fix_league_id = _cached_league_id(int(key[0]))
                m1_calibrated = _try_apply_recalibrator(
                    dict(m1_probs or {}), market_id=1, league_id=_fix_league_id,
                )
                model_probs = _derive_asian_handicap_probs(m1_calibrated, key[2])
                model_source = "derived_from_market_1"
                fallback_reason = None
        elif market_id in BASELINE_DEVIG_MARKET_IDS:
            # Corners (45), Cards (80): use Pinnacle baseline devig.
            baseline_provider = market_45_baseline_provider or _predict_market_45_probs_from_baseline
            baseline_probs, baseline_error = baseline_provider(conn, int(key[0]), key[2], str(key[4]))
            if baseline_probs:
                model_probs = _normalize_probabilities(dict(baseline_probs))
                model_source = "baseline_bookmaker_4"
                fallback_reason = None
            else:
                model_probs = heuristic_probs
                model_source = "heuristic_fallback"
                fallback_reason = str(baseline_error or MARKET_45_FALLBACK_REASON)
        else:
            model_probs = heuristic_probs
            model_source = "heuristic_fallback"
            fallback_reason = "B2_MODEL_NOT_FOUND"

        for row in market_line_rows:
            sel = str(row["selection_key"])
            implied = implied_by_selection.get(sel)
            devig = devig_by_selection.get(sel)
            model_prob = model_probs.get(sel)

            ev: Optional[float] = None
            if model_prob is not None:
                try:
                    ev = float(model_prob) * float(row["odds"]) - 1.0
                except (TypeError, ValueError):
                    ev = None

            decision, reason = _decision_and_reason(ev=ev, model_prob=model_prob, min_prob=float(min_prob))
            reason = _reason_with_provenance(
                reason,
                model_source=model_source,
                fallback_reason=fallback_reason,
            )

            chosen_closing_flags.append(int(row["is_closing"]))
            items.append(
                {
                    "odds_snapshot_id": int(row["id"]),
                    "fixture_id": int(row["fixture_id"]),
                    "market_id": int(row["market_id"]),
                    "line": _to_line(row.get("line")),
                    "selection_key": sel,
                    "provider_selection": str(row["provider_selection"]),
                    "bookmaker_id": int(row["bookmaker_id"]),
                    "captured_at_utc": str(row["captured_at_utc"]),
                    "source": str(row["source"]),
                    "is_closing": bool(int(row["is_closing"])),
                    "odds": float(row["odds"]),
                    "implied_prob": implied,
                    "overround": overround,
                    "devig_prob": devig,
                    "model_prob": model_prob,
                    "model_source": model_source,
                    "ev": ev,
                    "decision": bool(decision),
                    "reason": reason,
                }
            )

    items.sort(
        key=lambda item: (
            int(item["market_id"]),
            _line_sort_key(_to_line(item.get("line"))),
            _selection_rank(int(item["market_id"]), str(item.get("selection_key") or "")),
            str(item.get("provider_selection") or ""),
            str(item.get("captured_at_utc") or ""),
            int(item.get("odds_snapshot_id") or 0),
        )
    )

    warnings.sort(
        key=lambda warning: (
            int(warning["market_id"]),
            _line_sort_key(_to_line(warning.get("line"))),
        )
    )

    as_of: Optional[str] = None
    if items:
        as_of = max(str(item["captured_at_utc"]) for item in items)

    chosen_is_closing: Optional[bool] = None
    if chosen_closing_flags:
        if all(flag == 1 for flag in chosen_closing_flags):
            chosen_is_closing = True
        elif all(flag == 0 for flag in chosen_closing_flags):
            chosen_is_closing = False
        else:
            chosen_is_closing = None

    return {
        "fixture_id": int(fixture_id),
        "bookmaker_id": int(bookmaker_id),
        "source": str(source),
        "prefer_is_closing": bool(prefer_is_closing),
        "chosen_is_closing": chosen_is_closing,
        "as_of_captured_at_utc": as_of,
        "min_prob": float(min_prob),
        "count": len(items),
        "warnings": warnings,
        "items": items,
    }
