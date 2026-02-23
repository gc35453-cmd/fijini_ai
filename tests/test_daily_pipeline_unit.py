import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import scripts.daily_pipeline as daily_pipeline


def test_validate_snapshot_date_accepts_utc_today() -> None:
    now_utc = datetime(2026, 2, 22, 12, 0, tzinfo=timezone.utc)
    assert daily_pipeline._validate_snapshot_date("2026-02-22", now_utc=now_utc) == "2026-02-22"


def test_validate_snapshot_date_rejects_invalid_format() -> None:
    now_utc = datetime(2026, 2, 22, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(SystemExit, match=r"Expected YYYY-MM-DD"):
        daily_pipeline._validate_snapshot_date("22/02/2026", now_utc=now_utc)


def test_validate_snapshot_date_rejects_non_today_utc() -> None:
    now_utc = datetime(2026, 2, 22, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(SystemExit, match=r"must match UTC today 2026-02-22"):
        daily_pipeline._validate_snapshot_date("2026-02-21", now_utc=now_utc)
