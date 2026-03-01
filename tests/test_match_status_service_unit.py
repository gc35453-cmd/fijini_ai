import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.match_status_service import (  # noqa: E402
    STATUS_CATEGORY_CANCELLED,
    STATUS_CATEGORY_ENDED,
    STATUS_CATEGORY_LIVE,
    STATUS_CATEGORY_POSTPONED,
    STATUS_CATEGORY_SCHED,
    STATUS_CATEGORY_SUSPENDED,
    STATUS_CATEGORY_UNKNOWN,
    classify_provider_status,
    is_incident_category,
    normalize_provider_status,
)


# -------------------------------------------------------------------
# normalize_provider_status
# -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("  ", None),
        ("FT", "FT"),
        ("ft", "FT"),
        (" aet ", "AET"),
        ("Pen", "PEN"),
    ],
)
def test_normalize_provider_status(raw, expected):
    assert normalize_provider_status(raw) == expected


# -------------------------------------------------------------------
# classify_provider_status — one representative per category
# -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected_category"),
    [
        # SCHED
        ("NS", STATUS_CATEGORY_SCHED),
        ("TBD", STATUS_CATEGORY_SCHED),
        ("TBA", STATUS_CATEGORY_SCHED),
        # LIVE
        ("1H", STATUS_CATEGORY_LIVE),
        ("HT", STATUS_CATEGORY_LIVE),
        ("2H", STATUS_CATEGORY_LIVE),
        ("ET", STATUS_CATEGORY_LIVE),
        ("BT", STATUS_CATEGORY_LIVE),
        ("P", STATUS_CATEGORY_LIVE),
        ("LIVE", STATUS_CATEGORY_LIVE),
        ("INT", STATUS_CATEGORY_LIVE),
        # ENDED
        ("FT", STATUS_CATEGORY_ENDED),
        ("AET", STATUS_CATEGORY_ENDED),
        ("PEN", STATUS_CATEGORY_ENDED),
        # POSTPONED
        ("PST", STATUS_CATEGORY_POSTPONED),
        # SUSPENDED
        ("SUSP", STATUS_CATEGORY_SUSPENDED),
        ("ABD", STATUS_CATEGORY_SUSPENDED),
        # CANCELLED
        ("CANC", STATUS_CATEGORY_CANCELLED),
        ("AWD", STATUS_CATEGORY_CANCELLED),
        ("WO", STATUS_CATEGORY_CANCELLED),
        # UNKNOWN
        ("INVALID", STATUS_CATEGORY_UNKNOWN),
        (None, STATUS_CATEGORY_UNKNOWN),
        ("", STATUS_CATEGORY_UNKNOWN),
    ],
)
def test_classify_provider_status(raw, expected_category):
    assert classify_provider_status(raw) == expected_category


def test_classify_is_case_insensitive():
    assert classify_provider_status("ft") == STATUS_CATEGORY_ENDED
    assert classify_provider_status(" Ft ") == STATUS_CATEGORY_ENDED


# -------------------------------------------------------------------
# is_incident_category
# -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        (STATUS_CATEGORY_POSTPONED, True),
        (STATUS_CATEGORY_SUSPENDED, True),
        (STATUS_CATEGORY_CANCELLED, True),
        (STATUS_CATEGORY_UNKNOWN, True),
        (STATUS_CATEGORY_SCHED, False),
        (STATUS_CATEGORY_LIVE, False),
        (STATUS_CATEGORY_ENDED, False),
    ],
)
def test_is_incident_category(category, expected):
    assert is_incident_category(category) == expected
