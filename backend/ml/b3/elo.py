"""League-local ELO ratings for B3 feature engineering.

Computes pre-match ELO snapshots from historical fixtures.  Ratings are
keyed by ``(league_id, team_key)`` — each league maintains an independent
rating pool so that training (multi-league) and runtime (single-league)
produce identical results for the same league.

Frozen v1 scope: no goal-diff multiplier, momentum, deques, ranking,
persistence, or global cross-league ratings.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from backend.ml.common.data import FixtureRow


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EloConfig:
    """Tuneable constants for the ELO system."""

    base_rating: float = 1500.0
    k_factor: float = 20.0
    home_advantage: float = 60.0
    season_reversion: float = 0.67


@dataclass(frozen=True)
class EloSnapshot:
    """Pre-match ELO ratings for a single fixture."""

    home_elo_rating: float
    away_elo_rating: float
    diff_elo_rating: float  # home - away
    home_elo_expected_score: float  # logistic with HA


@dataclass
class EloState:
    """Result of a full ELO computation pass.

    Minimal v1 structure.  Do NOT add momentum, deques, ranking, or
    persistence.
    """

    snapshots: Dict[int, EloSnapshot] = field(default_factory=dict)
    ratings: Dict[Tuple[int, str], float] = field(default_factory=dict)
    last_seasons: Dict[Tuple[int, str], int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _expected_home_score(
    home_rating: float,
    away_rating: float,
    *,
    home_advantage: float,
) -> float:
    """Logistic expected score with home advantage.

    ``1 / (1 + 10^((away - (home + HA)) / 400))``
    """
    diff = away_rating - (home_rating + home_advantage)
    return 1.0 / (1.0 + 10.0 ** (diff / 400.0))


def _actual_home_score(goals_home: int, goals_away: int) -> float:
    """1.0 for home win, 0.5 for draw, 0.0 for away win."""
    if goals_home > goals_away:
        return 1.0
    if goals_home == goals_away:
        return 0.5
    return 0.0


def _apply_season_reversion(
    rating: float,
    *,
    base_rating: float,
    season_reversion: float,
) -> float:
    """Revert rating toward the base between seasons.

    ``new = base + (rating - base) * season_reversion``
    """
    return base_rating + (rating - base_rating) * season_reversion


def _update_pair(
    home_rating: float,
    away_rating: float,
    *,
    goals_home: int,
    goals_away: int,
    config: EloConfig,
) -> tuple[float, float]:
    """Apply K-factor update after a match result.

    Returns ``(new_home_rating, new_away_rating)``.
    """
    expected_home = _expected_home_score(
        home_rating, away_rating, home_advantage=config.home_advantage,
    )
    actual_home = _actual_home_score(goals_home, goals_away)

    new_home = home_rating + config.k_factor * (actual_home - expected_home)
    new_away = away_rating + config.k_factor * ((1.0 - actual_home) - (1.0 - expected_home))
    return new_home, new_away


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_elo_state(
    fixtures: List[FixtureRow],
    config: Optional[EloConfig] = None,
) -> EloState:
    """Single chronological pass over fixtures producing pre-match snapshots.

    Ratings are league-local: keyed by ``(league_id, team_key)``.

    For each fixture the function:

    1. Gets or initialises ratings for both teams (``base_rating`` if unknown).
    2. Applies ``season_reversion`` if the team enters a new season (once per
       season transition).
    3. Computes ``expected_score`` with ``home_advantage``.
    4. Saves a pre-match :class:`EloSnapshot` (**before** the update).
    5. Updates ratings with the actual result (**after** the snapshot).
    """
    cfg = config or EloConfig()

    ratings: Dict[Tuple[int, str], float] = {}
    last_seasons: Dict[Tuple[int, str], int] = {}
    snapshots: Dict[int, EloSnapshot] = {}

    for row in fixtures:
        lid = int(row.league_id)
        home_key = (lid, row.home_team_key)
        away_key = (lid, row.away_team_key)
        season = int(row.season)

        # --- Init or revert ratings ---
        for key in (home_key, away_key):
            if key not in ratings:
                ratings[key] = cfg.base_rating
                last_seasons[key] = season
            elif last_seasons[key] != season:
                ratings[key] = _apply_season_reversion(
                    ratings[key],
                    base_rating=cfg.base_rating,
                    season_reversion=cfg.season_reversion,
                )
                last_seasons[key] = season

        home_r = ratings[home_key]
        away_r = ratings[away_key]

        # --- Pre-match snapshot ---
        expected_home = _expected_home_score(
            home_r, away_r, home_advantage=cfg.home_advantage,
        )
        snapshots[row.fixture_id] = EloSnapshot(
            home_elo_rating=home_r,
            away_elo_rating=away_r,
            diff_elo_rating=home_r - away_r,
            home_elo_expected_score=expected_home,
        )

        # --- Post-match update ---
        new_home, new_away = _update_pair(
            home_r, away_r,
            goals_home=int(row.goals_home),
            goals_away=int(row.goals_away),
            config=cfg,
        )
        ratings[home_key] = new_home
        ratings[away_key] = new_away

    return EloState(
        snapshots=snapshots,
        ratings=ratings,
        last_seasons=last_seasons,
    )


def resolve_runtime_elo_snapshot(
    state: EloState,
    *,
    fixture_id: int,
    league_id: int,
    home_team_key: str,
    away_team_key: str,
    season: int,
    config: Optional[EloConfig] = None,
) -> EloSnapshot:
    """Resolve ELO snapshot for a fixture.

    Contract
    --------
    - NEVER includes the target fixture in the calculation.
    - Only uses ratings derived from FT fixtures processed before the target.
    - If the team enters a new season vs ``state.last_seasons``, applies
      ``season_reversion`` once.
    - If the team has no history in this league, uses ``base_rating``.
    - Returns the pre-computed snapshot if ``fixture_id`` is found in
      ``state.snapshots`` (training / backtest path).
    - Falls back to final-state ratings for upcoming fixtures (runtime path).

    Side-effect free
    ----------------
    Does **not** mutate ``state.ratings`` or ``state.last_seasons``.  Season
    reversion in the fallback path is applied on local copies only.
    """
    # Fast path: fixture already computed (training / backtest).
    if fixture_id in state.snapshots:
        return state.snapshots[fixture_id]

    # Slow path: runtime — fixture not yet finished.
    cfg = config or EloConfig()

    home_key = (int(league_id), home_team_key)
    away_key = (int(league_id), away_team_key)

    # Local copies — never mutate state.
    home_r = state.ratings.get(home_key, cfg.base_rating)
    away_r = state.ratings.get(away_key, cfg.base_rating)

    # Season reversion on local copies if needed.
    home_last = state.last_seasons.get(home_key)
    if home_last is not None and home_last != season:
        home_r = _apply_season_reversion(
            home_r, base_rating=cfg.base_rating,
            season_reversion=cfg.season_reversion,
        )

    away_last = state.last_seasons.get(away_key)
    if away_last is not None and away_last != season:
        away_r = _apply_season_reversion(
            away_r, base_rating=cfg.base_rating,
            season_reversion=cfg.season_reversion,
        )

    expected_home = _expected_home_score(
        home_r, away_r, home_advantage=cfg.home_advantage,
    )

    return EloSnapshot(
        home_elo_rating=home_r,
        away_elo_rating=away_r,
        diff_elo_rating=home_r - away_r,
        home_elo_expected_score=expected_home,
    )


# ---------------------------------------------------------------------------
# Feature injection helper
# ---------------------------------------------------------------------------

_ELO_FEATURE_KEYS = (
    "home_elo_rating",
    "away_elo_rating",
    "diff_elo_rating",
    "home_elo_expected_score",
)


def build_elo_features(snapshot: EloSnapshot) -> Dict[str, float]:
    """Return the 4-feature dict for injection into the B3 payload."""
    return {
        "home_elo_rating": snapshot.home_elo_rating,
        "away_elo_rating": snapshot.away_elo_rating,
        "diff_elo_rating": snapshot.diff_elo_rating,
        "home_elo_expected_score": snapshot.home_elo_expected_score,
    }
