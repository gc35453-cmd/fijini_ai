# tests/test_devig_unit.py
"""Unit tests for backend.devig — Power Method and proportional devigging."""
import pytest

from backend.devig import power_devig, proportional_devig


# ---------------------------------------------------------------------------
# Sum-to-one
# ---------------------------------------------------------------------------

class TestPowerDevigSumsToOne:

    def test_1x2_market(self):
        """3-way market (home/draw/away) sums to 1.0."""
        implied = {
            "home": 1.0 / 2.10,
            "draw": 1.0 / 3.40,
            "away": 1.0 / 3.50,
        }
        result = power_devig(implied)
        assert abs(sum(result.values()) - 1.0) < 1e-10

    def test_binary_market_over_under(self):
        """2-way market (over/under) sums to 1.0."""
        implied = {"over": 1.0 / 1.90, "under": 1.0 / 1.90}
        result = power_devig(implied)
        assert abs(sum(result.values()) - 1.0) < 1e-10

    def test_binary_market_btts(self):
        """2-way market (BTTS yes/no) sums to 1.0."""
        implied = {"yes": 1.0 / 1.80, "no": 1.0 / 2.05}
        result = power_devig(implied)
        assert abs(sum(result.values()) - 1.0) < 1e-10


# ---------------------------------------------------------------------------
# FLB correction direction
# ---------------------------------------------------------------------------

class TestFLBCorrection:

    def test_longshot_gets_lower_prob(self):
        """Power Method assigns LESS probability to the longshot than proportional."""
        # Odds with ~3% overround (not fair odds which have overround=1.0)
        implied = {"fav": 1.0 / 1.18, "longshot": 1.0 / 5.50}
        assert sum(implied.values()) > 1.01  # sanity: has margin
        power = power_devig(implied)
        prop = proportional_devig(implied)
        assert power["longshot"] < prop["longshot"]

    def test_favorite_gets_higher_prob(self):
        """Power Method assigns MORE probability to the favorite than proportional."""
        implied = {"fav": 1.0 / 1.18, "longshot": 1.0 / 5.50}
        power = power_devig(implied)
        prop = proportional_devig(implied)
        assert power["fav"] > prop["fav"]

    def test_1x2_longshot_correction(self):
        """In a 3-way market, the longest-odds selection gets the biggest downward shift."""
        implied = {
            "home": 1.0 / 1.50,   # favorite
            "draw": 1.0 / 4.00,   # mid
            "away": 1.0 / 7.00,   # longshot
        }
        power = power_devig(implied)
        prop = proportional_devig(implied)
        # The longshot should have the biggest negative difference
        diffs = {k: power[k] - prop[k] for k in implied}
        assert diffs["away"] < diffs["draw"] < diffs["home"]


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_equal_odds_matches_proportional(self):
        """When all odds are identical, Power Method = proportional."""
        implied = {"over": 1.0 / 1.90, "under": 1.0 / 1.90}
        power = power_devig(implied)
        prop = proportional_devig(implied)
        for k in implied:
            assert abs(power[k] - prop[k]) < 1e-10

    def test_no_margin(self):
        """Overround = 1.0 → return implied probs as-is."""
        # Two outcomes with odds summing to exactly 1.0 implied
        implied = {"a": 0.6, "b": 0.4}  # sum = 1.0
        result = power_devig(implied)
        assert abs(result["a"] - 0.6) < 1e-10
        assert abs(result["b"] - 0.4) < 1e-10

    def test_empty_input(self):
        """Empty dict → empty dict."""
        assert power_devig({}) == {}

    def test_proportional_empty(self):
        assert proportional_devig({}) == {}


# ---------------------------------------------------------------------------
# Convergence and robustness
# ---------------------------------------------------------------------------

class TestConvergence:

    def test_pinnacle_margin(self):
        """~2.5% overround (Pinnacle-like) converges correctly."""
        # Typical Pinnacle 1X2
        implied = {
            "home": 1.0 / 2.04,
            "draw": 1.0 / 3.55,
            "away": 1.0 / 3.90,
        }
        overround = sum(implied.values())
        assert 1.02 < overround < 1.04  # sanity: ~2-4% margin
        result = power_devig(implied)
        assert abs(sum(result.values()) - 1.0) < 1e-10

    def test_high_margin(self):
        """~10% overround (retail bookmaker) converges correctly."""
        implied = {
            "home": 1.0 / 1.80,
            "draw": 1.0 / 3.30,
            "away": 1.0 / 3.50,
        }
        overround = sum(implied.values())
        assert overround > 1.08  # sanity
        result = power_devig(implied)
        assert abs(sum(result.values()) - 1.0) < 1e-10

    def test_preserves_ordering(self):
        """Relative ordering (fav > draw > underdog) is preserved."""
        implied = {
            "home": 1.0 / 1.50,   # highest prob
            "draw": 1.0 / 4.00,   # mid
            "away": 1.0 / 7.00,   # lowest prob
        }
        result = power_devig(implied)
        assert result["home"] > result["draw"] > result["away"]


# ---------------------------------------------------------------------------
# Proportional method legacy consistency
# ---------------------------------------------------------------------------

class TestProportionalLegacy:

    def test_matches_inline_formula(self):
        """proportional_devig must match the old inline formula: imp / overround."""
        odds_map = {"home": 2.10, "draw": 3.40, "away": 3.50}
        implied = {k: 1.0 / v for k, v in odds_map.items()}
        overround = sum(implied.values())
        expected = {k: v / overround for k, v in implied.items()}

        result = proportional_devig(implied)
        for k in implied:
            assert abs(result[k] - expected[k]) < 1e-15
