from __future__ import annotations

from collections import Counter
from threading import Lock
from typing import Dict, Mapping

COUNTER_KEYS: tuple[str, ...] = (
    "router_reject_estricto_hoy_false",
    "router_reject_fecha_operativa_distinta_hoy",
    "router_skip_partido_fuera_operating_day",
    "router_skip_partido_kickoff_passed",
    "router_skip_partido_kickoff_missing_or_invalid",
    "service_skip_no_recent_analysis",
    "service_skip_missing_real_partido",
    "service_skip_analysis_timestamp_missing",
    "service_skip_analysis_stale",
    "service_skip_analysis_future_skew",
    "service_skip_missing_kickoff",
    "service_skip_kickoff_before_cutoff",
    "service_skip_operating_day_mismatch",
    "service_skip_pick_resolution_failed",
    "service_skip_probability_below_min",
    "service_skip_missing_cuota",
    "service_skip_pro_rules_filtered",
    "service_recommendations_empty_after_filters",
    "service_recommendations_emitted",
    "value_report_skip_invalid_captured_at",
    "value_report_skip_stale_snapshot",
)

_LOCK = Lock()
_COUNTERS: Counter[str] = Counter()


def increment(key: str, count: int = 1) -> None:
    metric_key = str(key or "").strip()
    try:
        inc = int(count)
    except (TypeError, ValueError):
        return

    if not metric_key or inc <= 0:
        return

    with _LOCK:
        _COUNTERS[metric_key] += inc


def increment_many(counts: Mapping[str, int]) -> None:
    if not counts:
        return

    normalized: Dict[str, int] = {}
    for raw_key, raw_count in counts.items():
        key = str(raw_key or "").strip()
        try:
            count = int(raw_count)
        except (TypeError, ValueError):
            continue
        if not key or count <= 0:
            continue
        normalized[key] = normalized.get(key, 0) + count

    if not normalized:
        return

    with _LOCK:
        for key, count in normalized.items():
            _COUNTERS[key] += count


def snapshot() -> Dict[str, int]:
    with _LOCK:
        out: Dict[str, int] = {
            key: int(_COUNTERS.get(key, 0))
            for key in COUNTER_KEYS
        }
        for key in sorted(_COUNTERS.keys()):
            if key not in out:
                out[key] = int(_COUNTERS[key])
    return out


def reset() -> None:
    with _LOCK:
        _COUNTERS.clear()
