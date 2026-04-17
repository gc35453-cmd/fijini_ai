import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.ml import backfill_fixtures_results as backfill  # noqa: E402
from scripts.ingest_fixtures_results import create_table_and_indexes  # noqa: E402


def _create_db(path: Path) -> None:
    with sqlite3.connect(str(path)) as conn:
        create_table_and_indexes(conn)
        conn.commit()


def _fixture(
    *,
    fixture_id: int,
    season: int,
    kickoff: str,
    status: str,
    goals_home: Any,
    goals_away: Any,
    home_team: str = "Home",
    away_team: str = "Away",
    league_id: int = 78,
) -> Dict[str, Any]:
    return {
        "fixture": {
            "id": fixture_id,
            "date": kickoff,
            "status": {"short": status},
        },
        "league": {
            "id": league_id,
            "season": season,
        },
        "teams": {
            "home": {"name": home_team},
            "away": {"name": away_team},
        },
        "goals": {
            "home": goals_home,
            "away": goals_away,
        },
    }


def _meta(
    *,
    fixtures: List[Dict[str, Any]],
    current: int | None = None,
    total: int | None = None,
    rate_limited: bool = False,
    api_error: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "fixtures": list(fixtures),
        "api_calls": 1,
        "rate_limited": bool(rate_limited),
        "api_error": api_error,
    }
    if current is not None and total is not None:
        out["paging"] = {"current": int(current), "total": int(total)}
    return out


def _run_cli(
    *,
    monkeypatch,
    db_path: Path,
    per_page: Dict[Tuple[int, int], Dict[str, Any]],
    seasons: List[int],
    extra_args: List[str] | None = None,
) -> Tuple[int, List[Tuple[int, int, str | None]]]:
    calls: List[Tuple[int, int, str | None]] = []

    def fake_fetch_fixtures_by_league_season_meta(
        league_id: int,
        season: int,
        from_date: str | None = None,
        to_date: str | None = None,
        page: int | None = None,
        status: str | None = None,
    ) -> Dict[str, Any]:
        page_no = int(page or 1)
        calls.append((int(league_id), int(season), str(status) if status is not None else None))
        return dict(
            per_page.get(
                (int(season), page_no),
                _meta(fixtures=[], current=1, total=1),
            )
        )

    monkeypatch.setattr(
        backfill.api_football_service,
        "fetch_fixtures_by_league_season_meta",
        fake_fetch_fixtures_by_league_season_meta,
    )

    args: List[str] = [
        "--league-id",
        "78",
        "--db-path",
        str(db_path),
    ]
    for season in seasons:
        args.extend(["--season", str(season)])
    if extra_args:
        args.extend(extra_args)

    return backfill.main(args), calls


def test_backfill_inserts_only_valid_ft_rows_and_is_idempotent(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_idempotent.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=101,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=2,
                    goals_away=1,
                ),
                _fixture(
                    fixture_id=102,
                    season=2024,
                    kickoff="2026-02-14T13:00:00Z",
                    status="FT",
                    goals_home=0,
                    goals_away=0,
                ),
                _fixture(
                    fixture_id=103,
                    season=2024,
                    kickoff="2026-02-14T14:00:00Z",
                    status="NS",
                    goals_home=None,
                    goals_away=None,
                ),
            ]
        )
    }

    rc_1, calls_1 = _run_cli(
        monkeypatch=monkeypatch,
        db_path=db_path,
        per_page=payload_map,
        seasons=[2024],
    )
    captured_1 = capsys.readouterr()
    assert rc_1 == 0
    assert calls_1 == [(78, 2024, "FT")]
    assert "inserted=2" in captured_1.out
    assert "updated=0" in captured_1.out
    assert "skipped_non_ft=1" in captured_1.out

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results WHERE fixture_id = 103").fetchone()[0] == 0

    rc_2, _ = _run_cli(
        monkeypatch=monkeypatch,
        db_path=db_path,
        per_page=payload_map,
        seasons=[2024],
    )
    captured_2 = capsys.readouterr()
    assert rc_2 == 0
    assert "inserted=0" in captured_2.out
    assert "updated=2" in captured_2.out

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 2


def test_backfill_updates_existing_ft_fixture_without_row_growth(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_update.db"
    _create_db(db_path)

    payload_v1 = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=2001,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=1,
                    goals_away=0,
                    home_team="Alpha",
                    away_team="Beta",
                )
            ]
        )
    }
    payload_v2 = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=2001,
                    season=2024,
                    kickoff="2026-02-14T12:30:00Z",
                    status="FT",
                    goals_home=3,
                    goals_away=2,
                    home_team="Alpha Updated",
                    away_team="Beta Updated",
                )
            ]
        )
    }

    assert _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_v1, seasons=[2024])[0] == 0
    capsys.readouterr()
    assert _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_v2, seasons=[2024])[0] == 0
    capsys.readouterr()

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 1
        row = conn.execute(
            """
            SELECT kickoff_utc, home_team, away_team, goals_home, goals_away, status
            FROM fixtures_results
            WHERE fixture_id = 2001
            """
        ).fetchone()
    assert row == (
        "2026-02-14T12:30:00.000000Z",
        "Alpha Updated",
        "Beta Updated",
        3,
        2,
        "FT",
    )


def test_backfill_kickoff_offset_normalizes_to_utc_z(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_kickoff_offset.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=3001,
                    season=2024,
                    kickoff="2026-02-14T00:46:16-03:00",
                    status="FT",
                    goals_home=2,
                    goals_away=1,
                )
            ]
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    capsys.readouterr()
    assert rc == 0

    with sqlite3.connect(str(db_path)) as conn:
        kickoff = conn.execute(
            "SELECT kickoff_utc FROM fixtures_results WHERE fixture_id = 3001"
        ).fetchone()[0]
    assert kickoff == "2026-02-14T03:46:16.000000Z"
    assert kickoff.endswith("Z")


def test_backfill_kickoff_z_input_remains_canonical_without_double_conversion(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_kickoff_z.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=3002,
                    season=2024,
                    kickoff="2026-02-14T03:46:16Z",
                    status="FT",
                    goals_home=1,
                    goals_away=1,
                )
            ]
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    capsys.readouterr()
    assert rc == 0

    with sqlite3.connect(str(db_path)) as conn:
        kickoff = conn.execute(
            "SELECT kickoff_utc FROM fixtures_results WHERE fixture_id = 3002"
        ).fetchone()[0]
    assert kickoff == "2026-02-14T03:46:16.000000Z"


def test_backfill_unparsable_kickoff_is_skipped_and_counted(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_bad_kickoff.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=4001,
                    season=2024,
                    kickoff="not-a-date",
                    status="FT",
                    goals_home=2,
                    goals_away=1,
                )
            ]
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    captured = capsys.readouterr()
    assert rc == 0
    assert "skipped_unparsable_kickoff=1" in captured.out

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 0


def test_backfill_api_error_exits_non_zero_without_db_mutation(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_api_error.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[],
            current=1,
            total=3,
            api_error={
                "reason": "api_response_errors",
                "detail": "boom",
                "errors": {
                    "ids": "Invalid ids format",
                    "season": "Unsupported season",
                },
            },
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    captured = capsys.readouterr()
    assert rc == 1
    assert "backfill_fetch_diagnostic" in captured.err
    assert "league_id=78" in captured.err
    assert "season=2024" in captured.err
    assert "paging_current=1" in captured.err
    assert "paging_total=3" in captured.err
    assert "reason=api_response_errors" in captured.err
    assert "errors_preview=" in captured.err
    assert "ids=Invalid ids format" in captured.err
    assert "api_error=api_response_errors" in captured.err

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 0


def test_backfill_rate_limited_true_exits_non_zero_without_db_mutation(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_rate_limited.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[],
            current=1,
            total=2,
            rate_limited=True,
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    captured = capsys.readouterr()
    assert rc == 1
    assert "backfill_fetch_diagnostic" in captured.err
    assert "league_id=78" in captured.err
    assert "season=2024" in captured.err
    assert "paging_current=1" in captured.err
    assert "paging_total=2" in captured.err
    assert "reason=rate_limited" in captured.err
    assert "errors_preview=[]" in captured.err
    assert "rate_limited=true" in captured.err

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 0


def test_backfill_write_failure_rolls_back_entire_transaction_with_trigger_abort(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_trigger_abort.db"
    _create_db(db_path)

    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TRIGGER trg_abort_fixture_999999
            BEFORE INSERT ON fixtures_results
            WHEN NEW.fixture_id = 999999
            BEGIN
                SELECT RAISE(ABORT, 'blocked fixture_id');
            END;
            """
        )
        conn.commit()

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=100,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=1,
                    goals_away=0,
                ),
                _fixture(
                    fixture_id=999999,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=2,
                    goals_away=1,
                ),
            ]
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    captured = capsys.readouterr()
    assert rc == 1
    assert "write_failed=" in captured.err

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 0


def test_backfill_latest_wins_dedupe_uses_deterministic_page_order(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_latest_wins.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=7001,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=1,
                    goals_away=0,
                ),
                _fixture(
                    fixture_id=7001,
                    season=2024,
                    kickoff="2026-02-14T12:30:00Z",
                    status="FT",
                    goals_home=4,
                    goals_away=3,
                )
            ],
            current=1,
            total=1,
        ),
    }

    rc, calls = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    capsys.readouterr()
    assert rc == 0
    assert calls == [(78, 2024, "FT")]

    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            "SELECT kickoff_utc, goals_home, goals_away FROM fixtures_results WHERE fixture_id = 7001"
        ).fetchone()
    assert row == ("2026-02-14T12:30:00.000000Z", 4, 3)


def test_backfill_global_caps_and_season_order_are_deterministic(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_caps.db"
    _create_db(db_path)

    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=2402,
                    season=2024,
                    kickoff="2026-02-14T05:00:00Z",
                    status="FT",
                    goals_home=1,
                    goals_away=0,
                ),
                _fixture(
                    fixture_id=2401,
                    season=2024,
                    kickoff="2026-02-14T04:00:00Z",
                    status="FT",
                    goals_home=2,
                    goals_away=1,
                )
            ],
            current=1,
            total=1,
        ),
        (2025, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=2501,
                    season=2025,
                    kickoff="2026-02-14T03:00:00Z",
                    status="FT",
                    goals_home=3,
                    goals_away=2,
                )
            ],
            current=1,
            total=1,
        ),
    }

    rc, calls = _run_cli(
        monkeypatch=monkeypatch,
        db_path=db_path,
        per_page=payload_map,
        seasons=[2025, 2024],
        extra_args=["--max-pages", "2", "--max-fixtures", "1"],
    )
    captured = capsys.readouterr()

    assert rc == 0
    assert calls == [(78, 2024, "FT"), (78, 2025, "FT")]
    assert "fetched=3" in captured.out
    assert "inserted=1" in captured.out
    assert "backfill_warning max_pages_ignored pagination_not_supported value=2" in captured.err

    with sqlite3.connect(str(db_path)) as conn:
        rows = conn.execute(
            "SELECT fixture_id FROM fixtures_results ORDER BY fixture_id ASC"
        ).fetchall()
    assert rows == [(2401,)]


def test_backfill_rejects_synthetic_fixture_id_in_api_football_mode(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_synthetic.db"
    _create_db(db_path)

    monkeypatch.setattr("backend.config.DATA_SOURCE_MODE", "api_football", raising=False)
    monkeypatch.delenv("ALLOW_SYNTHETIC_FIXTURE_IDS", raising=False)

    synthetic_id = backfill.SYNTHETIC_FIXTURE_ID_THRESHOLD + 42
    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=synthetic_id,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=1,
                    goals_away=0,
                )
            ]
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    captured = capsys.readouterr()
    assert rc == 1
    assert "refusing synthetic fixture_id" in captured.err

    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0] == 0


def test_backfill_allows_synthetic_fixture_id_with_override(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "backfill_synthetic_allowed.db"
    _create_db(db_path)

    monkeypatch.setattr("backend.config.DATA_SOURCE_MODE", "api_football", raising=False)
    monkeypatch.setenv("ALLOW_SYNTHETIC_FIXTURE_IDS", "1")

    synthetic_id = backfill.SYNTHETIC_FIXTURE_ID_THRESHOLD + 7
    payload_map = {
        (2024, 1): _meta(
            fixtures=[
                _fixture(
                    fixture_id=synthetic_id,
                    season=2024,
                    kickoff="2026-02-14T12:00:00Z",
                    status="FT",
                    goals_home=1,
                    goals_away=0,
                )
            ]
        )
    }

    rc, _ = _run_cli(monkeypatch=monkeypatch, db_path=db_path, per_page=payload_map, seasons=[2024])
    capsys.readouterr()
    assert rc == 0

    with sqlite3.connect(str(db_path)) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM fixtures_results WHERE fixture_id = ?",
            (synthetic_id,),
        ).fetchone()[0]
    assert count == 1


def test_backfill_fails_if_db_file_is_missing(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "missing_backfill.db"
    assert not db_path.exists()

    rc, calls = _run_cli(
        monkeypatch=monkeypatch,
        db_path=db_path,
        per_page={},
        seasons=[2024],
    )
    captured = capsys.readouterr()

    assert rc == 1
    assert calls == []
    assert "missing_db_path=" in captured.err
