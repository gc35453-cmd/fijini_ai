"""Feature parity test: training vs runtime feature vectors must be identical.

If `build_b3_feature_dataset` (training path) and `build_runtime_feature_vector`
(runtime/inference path) produce different features for the same fixture, the model
is silently degraded in production.  This test catches training-serving skew.

Strategy:
  1. Insert N fixtures for a single league into an in-memory DB.
  2. Build the full training dataset via `build_b3_feature_dataset`.
  3. Pick a fixture from the middle (has both history and future context).
  4. Build the runtime vector via `build_runtime_feature_vector`.
  5. Assert all all features match within floating-point tolerance.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Dict, Optional

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.constants import FEATURE_NAMES
from backend.ml.b3.dataset import (
    StatsLookup,
    build_b3_feature_dataset,
    build_runtime_feature_vector,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_fixtures_results(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER
        )
        """
    )


def _create_fixture_statistics(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixture_statistics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER NOT NULL,
            team_name TEXT NOT NULL,
            shots_on_goal INTEGER,
            total_shots INTEGER,
            ball_possession REAL,
            corner_kicks INTEGER,
            yellow_cards INTEGER,
            expected_goals REAL,
            pass_accuracy REAL,
            UNIQUE(fixture_id, team_name)
        )
        """
    )


def _insert_fixture(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    kickoff_utc: str,
    home_team: str,
    away_team: str,
    goals_home: int,
    goals_away: int,
    league_id: int = 78,
    season: int = 2025,
) -> None:
    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id, league_id, season, kickoff_utc,
            home_team, away_team, status, goals_home, goals_away
        ) VALUES (?, ?, ?, ?, ?, ?, 'FT', ?, ?)
        """,
        (fixture_id, league_id, season, kickoff_utc,
         home_team, away_team, goals_home, goals_away),
    )


def _insert_stats(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    team_name: str,
    shots_on_goal: int = 5,
    total_shots: int = 12,
    possession: float = 55.0,
    corners: int = 4,
    yellows: int = 1,
    xg: float = 1.2,
    pass_acc: float = 82.0,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO fixture_statistics
            (fixture_id, team_name, shots_on_goal, total_shots,
             ball_possession, corner_kicks, yellow_cards,
             expected_goals, pass_accuracy)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (fixture_id, team_name, shots_on_goal, total_shots,
         possession, corners, yellows, xg, pass_acc),
    )


def _build_league_fixtures(conn: sqlite3.Connection, *, with_stats: bool = False) -> int:
    """Insert 15 fixtures for Bundesliga (league_id=78).

    Uses 4 teams with crossover matchups so H2H records are meaningful.
    Returns the fixture_id of the TARGET fixture (the one to compare).

    Fixture IDs and kickoff times are chronological to ensure fixture_id
    order matches kickoff_utc order (the normal API-Football case).
    """
    matchups = [
        # (fixture_id, day, home, away, gh, ga)
        (1001, "01", "Bayern Munich", "Borussia Dortmund", 3, 1),
        (1002, "02", "RB Leipzig", "Bayer Leverkusen", 1, 1),
        (1003, "04", "Borussia Dortmund", "RB Leipzig", 2, 0),
        (1004, "05", "Bayern Munich", "Bayer Leverkusen", 2, 1),
        (1005, "07", "RB Leipzig", "Bayern Munich", 0, 1),
        (1006, "08", "Bayer Leverkusen", "Borussia Dortmund", 1, 2),
        (1007, "10", "Bayern Munich", "RB Leipzig", 4, 0),
        (1008, "11", "Borussia Dortmund", "Bayer Leverkusen", 3, 3),
        (1009, "13", "Bayer Leverkusen", "Bayern Munich", 0, 2),
        (1010, "14", "RB Leipzig", "Borussia Dortmund", 1, 1),
        # TARGET: fixture 1011 — Bayern vs Dortmund (H2H rematch)
        (1011, "16", "Bayern Munich", "Borussia Dortmund", 2, 2),
        # Post-target fixtures (should NOT affect the target's features)
        (1012, "18", "Bayer Leverkusen", "RB Leipzig", 1, 0),
        (1013, "20", "Borussia Dortmund", "Bayern Munich", 1, 3),
        (1014, "22", "Bayern Munich", "Bayer Leverkusen", 1, 0),
        (1015, "24", "RB Leipzig", "Bayer Leverkusen", 2, 1),
    ]

    for fid, day, home, away, gh, ga in matchups:
        _insert_fixture(
            conn,
            fixture_id=fid,
            kickoff_utc=f"2025-01-{day}T15:30:00Z",
            home_team=home,
            away_team=away,
            goals_home=gh,
            goals_away=ga,
        )

    if with_stats:
        for fid, day, home, away, gh, ga in matchups:
            _insert_stats(conn, fixture_id=fid, team_name=home,
                          shots_on_goal=gh + 3, total_shots=gh + 8,
                          possession=55.0, corners=4, yellows=1,
                          xg=gh * 0.8 + 0.5, pass_acc=82.0)
            _insert_stats(conn, fixture_id=fid, team_name=away,
                          shots_on_goal=ga + 2, total_shots=ga + 7,
                          possession=45.0, corners=3, yellows=2,
                          xg=ga * 0.7 + 0.4, pass_acc=78.0)

    conn.commit()
    return 1011  # target fixture_id


def _get_training_row_for_fixture(
    conn: sqlite3.Connection,
    fixture_id: int,
    stats_lookup: Optional[StatsLookup] = None,
) -> Dict[str, float]:
    """Extract the training feature row for a specific fixture_id."""
    dataset = build_b3_feature_dataset(
        conn, league_id=78, stats_lookup=stats_lookup,
    )
    for row in dataset["rows"]:
        if int(row["fixture_id"]) == fixture_id:
            return {k: row[k] for k in FEATURE_NAMES}
    raise ValueError(f"fixture_id {fixture_id} not found in training dataset")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestFeatureParity:
    """Training and runtime feature vectors must match for the same fixture."""

    # Features that intentionally differ between training and runtime:
    # Training uses incremental league avg (prevents temporal leakage),
    # runtime uses static league avg (all finished fixtures). Small divergence
    # is expected and correct.
    _LEAGUE_AVG_FEATURES = {
        "home_goals_for_vs_league_avg",
        "home_goals_against_vs_league_avg",
        "away_goals_for_vs_league_avg",
        "away_goals_against_vs_league_avg",
    }

    def test_parity_without_stats(self) -> None:
        """All features should be identical except league-avg (incremental in training)."""
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        target_id = _build_league_fixtures(conn, with_stats=False)

        training_vec = _get_training_row_for_fixture(conn, target_id)
        runtime_vec = build_runtime_feature_vector(conn, fixture_id=target_id)

        assert runtime_vec is not None, "runtime returned None for valid fixture"
        assert len(training_vec) == len(FEATURE_NAMES)
        assert len(runtime_vec) >= len(FEATURE_NAMES)

        mismatches = []
        for feat in FEATURE_NAMES:
            t_val = training_vec[feat]
            r_val = runtime_vec[feat]
            if abs(t_val - r_val) > 1e-9:
                mismatches.append((feat, t_val, r_val, abs(t_val - r_val)))

        # League avg features may diverge due to incremental vs static computation.
        unexpected = [m for m in mismatches if m[0] not in self._LEAGUE_AVG_FEATURES]
        assert unexpected == [], (
            f"{len(unexpected)} features diverge between training and runtime:\n"
            + "\n".join(
                f"  {name}: training={t:.6f} runtime={r:.6f} diff={d:.2e}"
                for name, t, r, d in unexpected[:10]
            )
        )
        # League avg divergence should be small (< 0.2 goals).
        league_avg_diffs = [m for m in mismatches if m[0] in self._LEAGUE_AVG_FEATURES]
        for name, t_val, r_val, diff in league_avg_diffs:
            assert diff < 0.2, (
                f"{name} divergence too large: training={t_val:.4f} runtime={r_val:.4f}"
            )

    def test_parity_with_stats(self) -> None:
        """Parity holds when fixture_statistics are present."""
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        _create_fixture_statistics(conn)
        target_id = _build_league_fixtures(conn, with_stats=True)

        # Runtime loads stats from DB automatically.
        # Training needs the same stats_lookup passed explicitly.
        from backend.ml.b3.dataset import _load_stats_lookup_from_db
        stats_lookup = _load_stats_lookup_from_db(conn)

        training_vec = _get_training_row_for_fixture(
            conn, target_id, stats_lookup=stats_lookup,
        )
        runtime_vec = build_runtime_feature_vector(conn, fixture_id=target_id)

        assert runtime_vec is not None

        mismatches = []
        for feat in FEATURE_NAMES:
            t_val = training_vec[feat]
            r_val = runtime_vec[feat]
            if abs(t_val - r_val) > 1e-9:
                mismatches.append((feat, t_val, r_val, abs(t_val - r_val)))

        # League avg features may diverge due to incremental vs static computation.
        unexpected = [m for m in mismatches if m[0] not in self._LEAGUE_AVG_FEATURES]
        assert unexpected == [], (
            f"{len(unexpected)} features diverge (with stats):\n"
            + "\n".join(
                f"  {name}: training={t:.6f} runtime={r:.6f} diff={d:.2e}"
                for name, t, r, d in unexpected[:10]
            )
        )
        league_avg_diffs = [m for m in mismatches if m[0] in self._LEAGUE_AVG_FEATURES]
        for name, t_val, r_val, diff in league_avg_diffs:
            assert diff < 0.2, (
                f"{name} divergence too large: training={t_val:.4f} runtime={r_val:.4f}"
            )

    def test_all_features_present(self) -> None:
        """Both paths should produce all contractual features."""
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        target_id = _build_league_fixtures(conn, with_stats=False)

        training_vec = _get_training_row_for_fixture(conn, target_id)
        runtime_vec = build_runtime_feature_vector(conn, fixture_id=target_id)

        assert runtime_vec is not None
        for feat in FEATURE_NAMES:
            assert feat in training_vec, f"Training missing: {feat}"
            assert feat in runtime_vec, f"Runtime missing: {feat}"

    def test_nonzero_features_exist(self) -> None:
        """With 10 prior fixtures, some features should be non-zero."""
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        target_id = _build_league_fixtures(conn, with_stats=False)

        runtime_vec = build_runtime_feature_vector(conn, fixture_id=target_id)
        assert runtime_vec is not None

        nonzero = [f for f in FEATURE_NAMES if abs(runtime_vec[f]) > 1e-9]
        # With 10 prior fixtures, we should have meaningful form, streak, H2H features
        assert len(nonzero) > 30, (
            f"Only {len(nonzero)} non-zero features — history might not be building"
        )

    def test_h2h_features_populated(self) -> None:
        """Target fixture is Bayern vs Dortmund rematch; H2H features should be non-zero."""
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        target_id = _build_league_fixtures(conn, with_stats=False)

        runtime_vec = build_runtime_feature_vector(conn, fixture_id=target_id)
        assert runtime_vec is not None

        # fixture 1001 is Bayern vs Dortmund (3-1), so H2H exists for fixture 1011
        h2h_features = [f for f in FEATURE_NAMES if f.startswith("h2h_")]
        nonzero_h2h = [f for f in h2h_features if abs(runtime_vec[f]) > 1e-9]
        assert len(nonzero_h2h) > 0, "H2H features should be populated for rematch fixture"

    def test_runtime_returns_none_for_missing_fixture(self) -> None:
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        result = build_runtime_feature_vector(conn, fixture_id=99999)
        assert result is None

    def test_first_fixture_has_zero_history_features(self) -> None:
        """The very first fixture should have all-zero form/streak features."""
        conn = sqlite3.connect(":memory:")
        _create_fixtures_results(conn)
        _build_league_fixtures(conn, with_stats=False)

        # Fixture 1001 is the first match — no prior history
        training_vec = _get_training_row_for_fixture(conn, 1001)
        runtime_vec = build_runtime_feature_vector(conn, fixture_id=1001)

        assert runtime_vec is not None

        # Form features should be 0 for the first fixture (no history)
        for feat in FEATURE_NAMES:
            if "last_5" in feat or "last_10" in feat or feat.startswith("h2h_"):
                t_val = training_vec[feat]
                r_val = runtime_vec[feat]
                assert abs(t_val - r_val) < 1e-9, (
                    f"First fixture parity failed for {feat}: "
                    f"training={t_val:.6f} runtime={r_val:.6f}"
                )
