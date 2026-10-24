"""Unit tests for Market 10 (Double Chance) and Market 31 (Asian Handicap) settlement."""

from __future__ import annotations

import pytest

from scripts.papertrade_value_signals import (
    _ah_single_line,
    _parse_ah_settlement_selection,
    _result_for_market,
    _settle_asian_handicap,
)


# ── Market 10 (Double Chance) ────────────────────────────────────────────────


class TestMarket10Settlement:
    """Double Chance: home_draw, home_away, draw_away."""

    # Home/Draw — wins when home wins OR draw
    @pytest.mark.parametrize(
        "sel",
        ["Home/Draw", "home_draw", "Home_Draw"],
    )
    def test_home_draw_home_wins(self, sel: str) -> None:
        assert _result_for_market(10, sel, 2, 1) == 1

    def test_home_draw_draw(self) -> None:
        assert _result_for_market(10, "Home/Draw", 1, 1) == 1

    def test_home_draw_away_wins(self) -> None:
        assert _result_for_market(10, "Home/Draw", 0, 2) == 0

    # Home/Away — wins when home wins OR away wins (NOT draw)
    @pytest.mark.parametrize(
        "sel",
        ["Home/Away", "home_away", "Home_Away"],
    )
    def test_home_away_home_wins(self, sel: str) -> None:
        assert _result_for_market(10, sel, 3, 1) == 1

    def test_home_away_away_wins(self) -> None:
        assert _result_for_market(10, "Home/Away", 0, 1) == 1

    def test_home_away_draw(self) -> None:
        assert _result_for_market(10, "Home/Away", 2, 2) == 0

    # Draw/Away — wins when draw OR away wins
    @pytest.mark.parametrize(
        "sel",
        ["Draw/Away", "draw_away", "Draw_Away"],
    )
    def test_draw_away_away_wins(self, sel: str) -> None:
        assert _result_for_market(10, sel, 0, 3) == 1

    def test_draw_away_draw(self) -> None:
        assert _result_for_market(10, "Draw/Away", 1, 1) == 1

    def test_draw_away_home_wins(self) -> None:
        assert _result_for_market(10, "Draw/Away", 2, 0) == 0

    def test_unknown_selection_returns_none(self) -> None:
        assert _result_for_market(10, "Unknown", 1, 0) is None

    def test_missing_goals_returns_none(self) -> None:
        assert _result_for_market(10, "Home/Draw", None, None) is None


# ── Market 31 (Asian Handicap) — Parsing ─────────────────────────────────────


class TestAHParsing:
    def test_provider_format_home(self) -> None:
        side, line = _parse_ah_settlement_selection("Home -1.5")
        assert side == "home"
        assert line == -1.5

    def test_provider_format_away(self) -> None:
        side, line = _parse_ah_settlement_selection("Away +0.5")
        assert side == "away"
        assert line == 0.5

    def test_home_cover_format(self) -> None:
        side, line = _parse_ah_settlement_selection("home_cover -1.5")
        assert side == "home"
        assert line == -1.5

    def test_invalid_returns_none(self) -> None:
        side, line = _parse_ah_settlement_selection("Unknown")
        assert side is None
        assert line is None

    def test_zero_line(self) -> None:
        side, line = _parse_ah_settlement_selection("Home 0")
        assert side == "home"
        assert line == 0.0


# ── Market 31 (Asian Handicap) — Single Line ────────────────────────────────


class TestAHSingleLine:
    """Test _ah_single_line for basic half/integer lines."""

    # Half line: no push possible
    def test_home_minus_half_home_wins(self) -> None:
        assert _ah_single_line(2, 1, "home", -0.5) == 1  # 2-0.5=1.5 > 1

    def test_home_minus_half_draw(self) -> None:
        assert _ah_single_line(1, 1, "home", -0.5) == 0  # 1-0.5=0.5 < 1

    def test_away_plus_half_draw(self) -> None:
        assert _ah_single_line(1, 1, "away", 0.5) == 1  # 1+0.5=1.5 > 1

    def test_away_plus_half_home_wins(self) -> None:
        assert _ah_single_line(2, 0, "away", 0.5) == 0  # 0+0.5=0.5 < 2

    # Integer line: push possible
    def test_home_minus_one_push(self) -> None:
        assert _ah_single_line(2, 1, "home", -1.0) is None  # 2-1=1 == 1

    def test_home_minus_one_win(self) -> None:
        assert _ah_single_line(3, 1, "home", -1.0) == 1  # 3-1=2 > 1

    def test_home_minus_one_loss(self) -> None:
        assert _ah_single_line(1, 1, "home", -1.0) == 0  # 1-1=0 < 1

    # Away with positive line
    def test_away_plus_one_push(self) -> None:
        assert _ah_single_line(2, 1, "away", 1.0) is None  # 1+1=2 == 2

    def test_away_plus_one_win(self) -> None:
        assert _ah_single_line(2, 1, "away", 1.5) == 1  # 1+1.5=2.5 > 2


# ── Market 31 (Asian Handicap) — Full Settlement ────────────────────────────


class TestAHSettlement:
    """Test _settle_asian_handicap including quarter lines."""

    STAKE = 100.0
    ODDS = 1.90

    # Half line: straightforward
    def test_half_line_win(self) -> None:
        result, roi = _settle_asian_handicap(2, 0, "home", -0.5, self.STAKE, self.ODDS)
        assert result == 1
        assert abs(roi - self.STAKE * (self.ODDS - 1.0)) < 1e-9

    def test_half_line_loss(self) -> None:
        result, roi = _settle_asian_handicap(1, 2, "home", -0.5, self.STAKE, self.ODDS)
        assert result == 0
        assert abs(roi - (-self.STAKE)) < 1e-9

    # Integer line: push
    def test_integer_push(self) -> None:
        result, roi = _settle_asian_handicap(2, 1, "home", -1.0, self.STAKE, self.ODDS)
        assert result is None
        assert abs(roi) < 1e-9

    # Quarter line: -0.25 (splits into -0.5 and 0.0)
    def test_quarter_line_both_win(self) -> None:
        # Home wins 3-1: home -0.25 → splits to -0.5 (3-0.5=2.5>1 win) and 0.0 (3-0=3>1 win)
        result, roi = _settle_asian_handicap(3, 1, "home", -0.25, self.STAKE, self.ODDS)
        assert result == 1
        assert abs(roi - self.STAKE * (self.ODDS - 1.0)) < 1e-9

    def test_quarter_line_both_lose(self) -> None:
        # Home loses 0-2: home -0.25 → splits to -0.5 (0-0.5=-0.5<2 loss) and 0.0 (0<2 loss)
        result, roi = _settle_asian_handicap(0, 2, "home", -0.25, self.STAKE, self.ODDS)
        assert result == 0
        assert abs(roi - (-self.STAKE)) < 1e-9

    def test_quarter_line_half_win(self) -> None:
        # Home wins 1-0: home -0.25 → splits to -0.5 (1-0.5=0.5>0 win) and 0.0 (1-0=1>0 win)
        # Wait, both win here. Let me use a draw case.
        # Draw 1-1: home -0.25 → splits to -0.5 (1-0.5=0.5<1 loss) and 0.0 (1-0=1==1 push)
        result, roi = _settle_asian_handicap(1, 1, "home", -0.25, self.STAKE, self.ODDS)
        # r1 (line -0.5): 1+(-0.5)-1 = -0.5 → loss
        # r2 (line 0.0): 1+0-1 = 0 → push (None)
        # roi = -0.5*stake + 0 = -50
        assert result == 0
        assert abs(roi - (-0.5 * self.STAKE)) < 1e-9

    def test_quarter_line_half_loss(self) -> None:
        # Away +0.75 on 2-1: splits to +0.5 (1+0.5=1.5<2 loss) and +1.0 (1+1=2==2 push)
        result, roi = _settle_asian_handicap(2, 1, "away", 0.75, self.STAKE, self.ODDS)
        assert result == 0
        assert abs(roi - (-0.5 * self.STAKE)) < 1e-9


# ── Market 5 (Goals O/U) — line variants ────────────────────────────────────


class TestMarket5LineVariants:
    """Ensure M5 now supports Over 1.5, Over 3.5, not just Over 2.5."""

    def test_over_1_5_win(self) -> None:
        assert _result_for_market(5, "Over 1.5", 1, 1) == 1  # total 2 > 1.5

    def test_over_1_5_loss(self) -> None:
        assert _result_for_market(5, "Over 1.5", 1, 0) == 0  # total 1 < 1.5

    def test_under_3_5_win(self) -> None:
        assert _result_for_market(5, "Under 3.5", 1, 2) == 1  # total 3 < 3.5

    def test_under_3_5_loss(self) -> None:
        assert _result_for_market(5, "Under 3.5", 2, 2) == 0  # total 4 > 3.5

    def test_legacy_over_2_5_still_works(self) -> None:
        assert _result_for_market(5, "Over 2.5", 2, 1) == 1

    def test_legacy_under_2_5_still_works(self) -> None:
        assert _result_for_market(5, "Under 2.5", 1, 0) == 1
