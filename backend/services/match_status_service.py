from __future__ import annotations

from typing import Optional

STATUS_CATEGORY_SCHED = "SCHED"
STATUS_CATEGORY_LIVE = "LIVE"
STATUS_CATEGORY_ENDED = "ENDED"
STATUS_CATEGORY_POSTPONED = "POSTPONED"
STATUS_CATEGORY_SUSPENDED = "SUSPENDED"
STATUS_CATEGORY_CANCELLED = "CANCELLED"
STATUS_CATEGORY_UNKNOWN = "UNKNOWN"

SCHEDULED_STATUSES: set[str] = {"NS", "TBD", "TBA"}
LIVE_STATUSES: set[str] = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT"}
ENDED_STATUSES: set[str] = {"FT", "AET", "PEN"}
POSTPONED_STATUSES: set[str] = {"PST"}
SUSPENDED_STATUSES: set[str] = {"SUSP", "ABD"}
CANCELLED_STATUSES: set[str] = {"CANC", "AWD", "WO"}


def normalize_provider_status(value: object) -> Optional[str]:
    raw = str(value or "").strip().upper()
    return raw if raw else None


def classify_provider_status(value: object) -> str:
    status = normalize_provider_status(value)
    if status is None:
        return STATUS_CATEGORY_UNKNOWN
    if status in LIVE_STATUSES:
        return STATUS_CATEGORY_LIVE
    if status in ENDED_STATUSES:
        return STATUS_CATEGORY_ENDED
    if status in SCHEDULED_STATUSES:
        return STATUS_CATEGORY_SCHED
    if status in POSTPONED_STATUSES:
        return STATUS_CATEGORY_POSTPONED
    if status in SUSPENDED_STATUSES:
        return STATUS_CATEGORY_SUSPENDED
    if status in CANCELLED_STATUSES:
        return STATUS_CATEGORY_CANCELLED
    return STATUS_CATEGORY_UNKNOWN


def is_incident_category(category: str) -> bool:
    return category in {
        STATUS_CATEGORY_POSTPONED,
        STATUS_CATEGORY_SUSPENDED,
        STATUS_CATEGORY_CANCELLED,
        STATUS_CATEGORY_UNKNOWN,
    }
