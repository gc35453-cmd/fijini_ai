"""Unit tests for apuestas_service multi-market signal wiring."""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from backend import models
from backend.services import apuestas_service


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_analisis(
    db_session,
    *,
    partido_id: int,
    prob_local: float = 0.55,
    prob_empate: float = 0.25,
    prob_visitante: float = 0.20,
    confianza: float = 0.90,
    kelly_json: str = "{}",
    equipo_local: str = "FC Test Home",
    equipo_visitante: str = "FC Test Away",
    fecha_analisis=None,
):
    """Insert an AnalisisIA row and return the ORM instance."""
    if fecha_analisis is None:
        fecha_analisis = datetime.now(timezone.utc)
    a = models.AnalisisIA(
        partido_id=partido_id,
        equipo_local=equipo_local,
        equipo_visitante=equipo_visitante,
        probabilidad_local=prob_local,
        probabilidad_empate=prob_empate,
        probabilidad_visitante=prob_visitante,
        confianza=confianza,
        kelly_json=kelly_json,
        fecha_analisis=fecha_analisis,
        recomendacion=None,
    )
    db_session.add(a)
    db_session.commit()
    db_session.refresh(a)
    return a


def _make_partido(
    db_session,
    *,
    match_id: str = "99999",
    equipo_local: str = "FC Test Home",
    equipo_visitante: str = "FC Test Away",
    liga: str = "Bundesliga",
    kickoff_offset_hours: float = 3,
):
    """Insert a Partido row and return the ORM instance."""
    from backend.models import Partido
    now_utc = datetime.now(timezone.utc)
    kickoff = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=kickoff_offset_hours)
    p = Partido(
        match_id=match_id,
        equipo_local=equipo_local,
        equipo_visitante=equipo_visitante,
        fecha=kickoff,
        liga=liga,
        stats_local="{}",
        stats_visitante="{}",
    )
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


def _model_kelly_json(
    market_1=None,
    market_5=None,
    market_8=None,
) -> str:
    """Build kelly_json with model_markets."""
    markets = {}
    if market_1 is not None:
        markets["1"] = market_1
    if market_5 is not None:
        markets["5"] = market_5
    if market_8 is not None:
        markets["8"] = market_8
    return json.dumps({"model_markets": markets})


_FULL_KELLY = _model_kelly_json(
    market_1={"home": 0.55, "draw": 0.25, "away": 0.20},
    market_5={"over": 0.58, "under": 0.42},
    market_8={"yes": 0.56, "no": 0.44},
)

_SIGNALS_3_MARKETS = [
    {
        "fixture_id": 99999, "market_id": 1, "market_name": "Match Winner",
        "selection": "Home", "odd_exec": 1.80, "fair_odds": 1.82,
        "edge": 0.05, "ev_market": 0.06, "p_ref_novig": 0.55,
        "computed_at_utc": "2026-02-26T10:00:00Z",
    },
    {
        "fixture_id": 99999, "market_id": 5, "market_name": "Goals Over/Under",
        "selection": "Over 2.5", "odd_exec": 1.95, "fair_odds": 1.72,
        "edge": 0.04, "ev_market": 0.05, "p_ref_novig": 0.58,
        "computed_at_utc": "2026-02-26T10:00:00Z",
    },
    {
        "fixture_id": 99999, "market_id": 8, "market_name": "Both Teams Score",
        "selection": "Yes", "odd_exec": 1.75, "fair_odds": 1.79,
        "edge": 0.03, "ev_market": 0.04, "p_ref_novig": 0.56,
        "computed_at_utc": "2026-02-26T10:00:00Z",
    },
]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def db_session(isolated_database):
    """Yield a SQLAlchemy session backed by the isolated test DB."""
    from backend.database import SessionLocal
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Tests: _fetch_signals_batch
# ---------------------------------------------------------------------------

class TestFetchSignalsBatch:
    def test_returns_empty_when_table_missing(self, db_session):
        """prematch_value_signals table not created yet → empty dict, no crash."""
        result = apuestas_service._fetch_signals_batch(db_session, [99999], "2026-02-26")
        assert result == {}

    def test_returns_empty_for_no_fixture_ids(self, db_session):
        result = apuestas_service._fetch_signals_batch(db_session, [], "2026-02-26")
        assert result == {}

    def test_returns_signals_grouped_by_fixture(self, db_session, isolated_database):
        """Insert signals into prematch_value_signals and verify batch read."""
        db_path = isolated_database
        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prematch_value_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snapshot_date TEXT NOT NULL,
                fixture_id INTEGER NOT NULL,
                league_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                kickoff_utc TEXT,
                home_team TEXT,
                away_team TEXT,
                status TEXT,
                goals_home INTEGER,
                goals_away INTEGER,
                market_id INTEGER NOT NULL,
                market_name TEXT NOT NULL,
                selection TEXT NOT NULL,
                bookmaker_ref_id INTEGER NOT NULL,
                bookmaker_ref_name TEXT NOT NULL,
                bookmaker_exec_id INTEGER NOT NULL,
                bookmaker_exec_name TEXT NOT NULL,
                odd_ref REAL,
                odd_exec REAL NOT NULL,
                p_ref_raw REAL,
                p_ref_novig REAL,
                fair_odds REAL,
                edge REAL,
                ev_market REAL,
                outcome INTEGER,
                computed_at_utc TEXT NOT NULL,
                note TEXT,
                UNIQUE(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
            )
        """)
        conn.execute("""
            INSERT INTO prematch_value_signals (
                snapshot_date, fixture_id, league_id, season, status,
                market_id, market_name, selection,
                bookmaker_ref_id, bookmaker_ref_name,
                bookmaker_exec_id, bookmaker_exec_name,
                odd_exec, p_ref_novig, fair_odds, edge, ev_market, computed_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            "2026-02-26", 99999, 78, 2025, "NS",
            1, "Match Winner", "Home",
            4, "Pinnacle", 11, "1xBet",
            1.80, 0.55, 1.82, 0.05, 0.06, "2026-02-26T10:00:00Z",
        ))
        conn.commit()
        conn.close()

        result = apuestas_service._fetch_signals_batch(db_session, [99999], "2026-02-26")
        assert 99999 in result
        assert len(result[99999]) == 1
        assert result[99999][0]["selection"] == "Home"
        assert result[99999][0]["odd_exec"] == 1.80

    def test_dedup_keeps_best_ev_market(self, db_session, isolated_database):
        """Multiple rows for same (fixture, market, selection) → keep best ev_market."""
        db_path = isolated_database
        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prematch_value_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snapshot_date TEXT NOT NULL,
                fixture_id INTEGER NOT NULL,
                league_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                kickoff_utc TEXT,
                home_team TEXT,
                away_team TEXT,
                status TEXT,
                goals_home INTEGER,
                goals_away INTEGER,
                market_id INTEGER NOT NULL,
                market_name TEXT NOT NULL,
                selection TEXT NOT NULL,
                bookmaker_ref_id INTEGER NOT NULL,
                bookmaker_ref_name TEXT NOT NULL,
                bookmaker_exec_id INTEGER NOT NULL,
                bookmaker_exec_name TEXT NOT NULL,
                odd_ref REAL,
                odd_exec REAL NOT NULL,
                p_ref_raw REAL,
                p_ref_novig REAL,
                fair_odds REAL,
                edge REAL,
                ev_market REAL,
                outcome INTEGER,
                computed_at_utc TEXT NOT NULL,
                note TEXT,
                UNIQUE(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
            )
        """)
        # Insert two rows: same fixture/market/selection, different bookmaker_ref_id
        for ref_id, ev in [(4, 0.08), (11, 0.03)]:
            conn.execute("""
                INSERT INTO prematch_value_signals (
                    snapshot_date, fixture_id, league_id, season, status,
                    market_id, market_name, selection,
                    bookmaker_ref_id, bookmaker_ref_name,
                    bookmaker_exec_id, bookmaker_exec_name,
                    odd_exec, p_ref_novig, fair_odds, edge, ev_market, computed_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                "2026-02-26", 99999, 78, 2025, "NS",
                1, "Match Winner", "Home",
                ref_id, "Ref", 11, "1xBet",
                1.80, 0.55, 1.82, 0.05, ev, "2026-02-26T10:00:00Z",
            ))
        conn.commit()
        conn.close()

        result = apuestas_service._fetch_signals_batch(db_session, [99999], "2026-02-26")
        assert len(result[99999]) == 1
        assert result[99999][0]["ev_market"] == 0.08  # best ev


# ---------------------------------------------------------------------------
# Tests: _get_model_prob_for_signal
# ---------------------------------------------------------------------------

class TestGetModelProbForSignal:
    def test_extracts_market_1_home(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=_FULL_KELLY)
        prob = apuestas_service._get_model_prob_for_signal(analisis, 1, "Home")
        assert prob == pytest.approx(0.55)

    def test_extracts_market_5_over(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=_FULL_KELLY)
        prob = apuestas_service._get_model_prob_for_signal(analisis, 5, "Over 2.5")
        assert prob == pytest.approx(0.58)

    def test_extracts_market_8_yes(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=_FULL_KELLY)
        prob = apuestas_service._get_model_prob_for_signal(analisis, 8, "Yes")
        assert prob == pytest.approx(0.56)

    def test_returns_none_for_old_kelly_json(self, db_session):
        partido = _make_partido(db_session)
        old_kelly = json.dumps({"apuesta_sugerida": 50.0})
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=old_kelly)
        assert apuestas_service._get_model_prob_for_signal(analisis, 5, "Over 2.5") is None

    def test_returns_none_for_empty_kelly_json(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json="{}")
        assert apuestas_service._get_model_prob_for_signal(analisis, 1, "Home") is None

    def test_returns_none_for_null_kelly_json(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=None)
        assert apuestas_service._get_model_prob_for_signal(analisis, 1, "Home") is None

    def test_market_5_startswith_over(self, db_session):
        """Market 5 labels are line-dependent: 'Over 3.5' should map to 'over'."""
        partido = _make_partido(db_session)
        kelly = _model_kelly_json(market_5={"over": 0.40, "under": 0.60})
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=kelly)
        assert apuestas_service._get_model_prob_for_signal(analisis, 5, "Over 3.5") == pytest.approx(0.40)


# ---------------------------------------------------------------------------
# Tests: _get_signal_confianza
# ---------------------------------------------------------------------------

class TestGetSignalConfianza:
    def test_market_1_returns_none(self, db_session):
        """Market 1 should use analisis.confianza directly (no override)."""
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=_FULL_KELLY)
        assert apuestas_service._get_signal_confianza(analisis, 1) is None

    def test_market_5_returns_max_prob(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=_FULL_KELLY)
        conf = apuestas_service._get_signal_confianza(analisis, 5)
        assert conf == pytest.approx(0.58)  # max(0.58, 0.42)

    def test_market_8_returns_max_prob(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json=_FULL_KELLY)
        conf = apuestas_service._get_signal_confianza(analisis, 8)
        assert conf == pytest.approx(0.56)  # max(0.56, 0.44)

    def test_missing_model_returns_none(self, db_session):
        partido = _make_partido(db_session)
        analisis = _make_analisis(db_session, partido_id=partido.id, kelly_json="{}")
        assert apuestas_service._get_signal_confianza(analisis, 5) is None


# ---------------------------------------------------------------------------
# Tests: _recomendacion_dedupe_key
# ---------------------------------------------------------------------------

class TestDedupeKey:
    def test_different_mercados_different_keys(self):
        rec1 = {"partido_id": 1, "mercado": "1X2", "pick": "Local"}
        rec2 = {"partido_id": 1, "mercado": "Ambos Anotan", "pick": "Sí"}
        assert apuestas_service._recomendacion_dedupe_key(rec1) != apuestas_service._recomendacion_dedupe_key(rec2)

    def test_same_mercado_same_pick_same_key(self):
        rec1 = {"partido_id": 1, "mercado": "1X2", "pick": "Local"}
        rec2 = {"partido_id": 1, "mercado": "1X2", "pick": "Local"}
        assert apuestas_service._recomendacion_dedupe_key(rec1) == apuestas_service._recomendacion_dedupe_key(rec2)

    def test_different_picks_same_mercado(self):
        rec1 = {"partido_id": 1, "mercado": "Goles O/U 2.5", "pick": "Over 2.5"}
        rec2 = {"partido_id": 1, "mercado": "Goles O/U 2.5", "pick": "Under 2.5"}
        assert apuestas_service._recomendacion_dedupe_key(rec1) != apuestas_service._recomendacion_dedupe_key(rec2)


# ---------------------------------------------------------------------------
# Tests: _generar_recomendaciones_desde_analisis (integration)
# ---------------------------------------------------------------------------

class TestGenerarRecomendaciones:
    def test_with_real_signals_returns_multi_market(self, db_session):
        """When signals exist, recommendations use real odds for all 3 markets."""
        partido = _make_partido(db_session, match_id="99999")
        analisis = _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=_FULL_KELLY, confianza=0.90,
        )

        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: _SIGNALS_3_MARKETS},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) == 3
        mercados = {r["mercado"] for r in recs}
        assert mercados == {"1X2", "Goles O/U 2.5", "Ambos Anotan"}

        # Real odds, not synthetic
        m1 = next(r for r in recs if r["mercado"] == "1X2")
        assert m1["cuota"] == 1.80
        assert m1["pick"] == "Local"

        m5 = next(r for r in recs if r["mercado"] == "Goles O/U 2.5")
        assert m5["cuota"] == 1.95
        assert m5["pick"] == "Over 2.5"

        m8 = next(r for r in recs if r["mercado"] == "Ambos Anotan")
        assert m8["cuota"] == 1.75
        assert m8["pick"] == "Sí"

    def test_without_signals_falls_back_to_synthetic(self, db_session):
        """No signals → synthetic 1X2 only."""
        partido = _make_partido(db_session, match_id="99999")
        _make_analisis(
            db_session, partido_id=partido.id,
            prob_local=0.70, prob_empate=0.15, prob_visitante=0.15,
            confianza=0.90, kelly_json="{}",
        )

        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) >= 1
        assert all(r["mercado"] == "1X2" for r in recs)

    def test_non_numeric_match_id_uses_synthetic(self, db_session):
        """Partido with match_id='TEST-XYZ' → synthetic fallback, no crash."""
        partido = _make_partido(db_session, match_id=f"TEST-XYZ-{uuid.uuid4()}")
        _make_analisis(
            db_session, partido_id=partido.id,
            prob_local=0.70, prob_empate=0.15, prob_visitante=0.15,
            confianza=0.90, kelly_json="{}",
        )

        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) >= 1
        assert recs[0]["mercado"] == "1X2"

    def test_ids_are_unique_compound(self, db_session):
        """All recommendation IDs are unique (compound format)."""
        partido = _make_partido(db_session, match_id="99999")
        analisis = _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=_FULL_KELLY, confianza=0.90,
        )

        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: _SIGNALS_3_MARKETS},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        ids = [r["id"] for r in recs]
        assert len(ids) == len(set(ids)), f"Duplicate IDs: {ids}"
        # Compound format: analisis.id * 1000 + market_id
        for rec in recs:
            assert rec["id"] >= 1000, f"ID should be compound: {rec['id']}"

    def test_signal_no_probability_skipped(self, db_session):
        """Signal with no model prob and no p_ref_novig is skipped with guardrail."""
        partido = _make_partido(db_session, match_id="99999")
        _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json="{}", confianza=0.90,
        )

        bad_signal = {
            "fixture_id": 99999, "market_id": 1, "market_name": "Match Winner",
            "selection": "Home", "odd_exec": 1.80, "fair_odds": 1.82,
            "edge": 0.05, "ev_market": 0.06, "p_ref_novig": None,
            "computed_at_utc": "2026-02-26T10:00:00Z",
        }
        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: [bad_signal]},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) == 0

    def test_low_ev_signal_filtered(self, db_session):
        """Signal with ev_market below threshold is filtered by pro-rules."""
        partido = _make_partido(db_session, match_id="99999")
        _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=_FULL_KELLY, confianza=0.90,
        )

        low_ev_signal = {
            "fixture_id": 99999, "market_id": 1, "market_name": "Match Winner",
            "selection": "Home", "odd_exec": 1.50, "fair_odds": 1.82,
            "edge": 0.01, "ev_market": 0.01, "p_ref_novig": 0.55,
            "computed_at_utc": "2026-02-26T10:00:00Z",
        }
        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: [low_ev_signal]},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) == 0

    def test_market_8_passes_relaxed_thresholds(self, db_session):
        """Market 8 with prob=0.56 passes (min_prob=0.48), not filtered."""
        partido = _make_partido(db_session, match_id="99999")
        _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=_FULL_KELLY, confianza=0.90,
        )

        m8_signal = {
            "fixture_id": 99999, "market_id": 8, "market_name": "Both Teams Score",
            "selection": "Yes", "odd_exec": 1.75, "fair_odds": 1.79,
            "edge": 0.03, "ev_market": 0.04, "p_ref_novig": 0.56,
            "computed_at_utc": "2026-02-26T10:00:00Z",
        }
        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: [m8_signal]},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) == 1
        assert recs[0]["mercado"] == "Ambos Anotan"
        assert recs[0]["pick"] == "Sí"

    def test_model_prob_preferred_over_p_ref_novig(self, db_session):
        """Model probability from kelly_json takes priority over p_ref_novig."""
        kelly = _model_kelly_json(
            market_1={"home": 0.65, "draw": 0.20, "away": 0.15},
        )
        partido = _make_partido(db_session, match_id="99999")
        _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=kelly, confianza=0.90,
        )

        signal = {
            "fixture_id": 99999, "market_id": 1, "market_name": "Match Winner",
            "selection": "Home", "odd_exec": 1.80, "fair_odds": 1.82,
            "edge": 0.05, "ev_market": 0.06, "p_ref_novig": 0.50,
            "computed_at_utc": "2026-02-26T10:00:00Z",
        }
        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: [signal]},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        assert len(recs) == 1
        # Model says 0.65, not p_ref_novig=0.50
        assert recs[0]["probabilidad"] == pytest.approx(0.65, abs=0.01)

    def test_dedupe_multi_market_keeps_all_markets(self, db_session):
        """Two analyses for same partido → dedupe keeps best per (mercado, pick)."""
        partido = _make_partido(db_session, match_id="99999")
        _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=_FULL_KELLY, confianza=0.90,
        )
        _make_analisis(
            db_session, partido_id=partido.id,
            kelly_json=_FULL_KELLY, confianza=0.90,
        )

        with patch.object(
            apuestas_service, "_fetch_signals_batch",
            return_value={99999: _SIGNALS_3_MARKETS},
        ):
            today = datetime.now(timezone.utc).date()
            recs = apuestas_service._generar_recomendaciones_desde_analisis(
                db=db_session,
                cantidad=10,
                min_probabilidad_modelo=0.3,
                partido_id=partido.id,
                operating_day=today,
            )

        # Should have 3 markets (not 1, which the old dedupe would produce)
        mercados = {r["mercado"] for r in recs}
        assert len(mercados) == 3
