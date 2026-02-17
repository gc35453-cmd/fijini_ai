from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


def parse_iso_utc_datetime(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def format_utc_z_microseconds(value: datetime) -> str:
    if not isinstance(value, datetime):
        raise TypeError(f"format_utc_z_microseconds expects datetime, got {type(value).__name__}")
    if value.tzinfo is None:
        value_utc = value.replace(tzinfo=timezone.utc)
    else:
        value_utc = value.astimezone(timezone.utc)
    return value_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_iso_kickoff_to_utc_z(value: Any) -> Optional[str]:
    parsed = parse_iso_utc_datetime(value)
    if parsed is None:
        return None
    return format_utc_z_microseconds(parsed)
