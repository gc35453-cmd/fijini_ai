from pathlib import Path
import os
import sqlite3
import sys
import uuid

import fastapi.concurrency
import fastapi.dependencies.utils
import fastapi.routing
import httpx
import pytest
import starlette.concurrency
import starlette.routing
from fastapi.security import OAuth2PasswordRequestForm

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import database, schemas  # noqa: E402
from backend.main import app  # noqa: E402
from backend.routers import usuarios  # noqa: E402


@pytest.fixture()
def anyio_backend():
    return "asyncio"


def _new_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}@example.com"


def _register_and_login_token(monkeypatch, *, admin: bool = True) -> str:
    email = _new_email("papertrade_upsert")
    password = "Pass12345!"

    if admin:
        existing = os.getenv("ADMIN_EMAILS", "")
        admin_emails = [item.strip() for item in existing.split(",") if item.strip()]
        if email.lower() not in {item.lower() for item in admin_emails}:
            admin_emails.append(email)
        monkeypatch.setenv("ADMIN_EMAILS", ",".join(admin_emails))

    db = database.SessionLocal()
    try:
        usuarios.registrar_usuario(
            schemas.UsuarioCreate(email=email, password=password),
            db,
        )
        login_data = usuarios.login(
            form_data=OAuth2PasswordRequestForm(
                username=email,
                password=password,
                scope="",
                client_id=None,
                client_secret=None,
            ),
            db=db,
        )
        return str(login_data["access_token"])
    finally:
        db.close()


def _create_papertrade_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_exec REAL NOT NULL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,
            kickoff_utc TEXT,
            status TEXT,
            p_ref_novig REAL,
            note TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            home_team_logo TEXT,
            away_team_logo TEXT,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            updated_at_utc TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _insert_signal(
    conn: sqlite3.Connection,
    snapshot_date: str,
    fixture_id: int,
    market_id: int,
    market_name: str,
    selection: str,
    odd_exec: float,
    edge: float,
    ev_market: float,
    p_ref_novig: float,
) -> None:
    conn.execute(
        """
        INSERT INTO prematch_value_signals (
            snapshot_date, fixture_id, market_id, market_name, selection,
            bookmaker_exec_id, bookmaker_exec_name, odd_exec,
            fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            snapshot_date,
            fixture_id,
            market_id,
            market_name,
            selection,
            11,
            "1xBet",
            odd_exec,
            2.0,
            edge,
            ev_market,
            "2026-02-07T19:30:00Z",
            "NS",
            p_ref_novig,
            None,
        ),
    )


@pytest.fixture()
async def api_client(monkeypatch, isolated_database):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")

    async def _run_direct(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(fastapi.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.dependencies.utils, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.concurrency, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.concurrency, "run_in_threadpool", _run_direct)

    async def _get_db_override():
        db = database.SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = _get_db_override

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.pop(database.get_db, None)


@pytest.mark.anyio
async def test_fixtures_results_upsert_allows_pick_then_settle_end_to_end(tmp_path, monkeypatch, api_client):
    db_path = tmp_path / "papertrade_upsert_e2e.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    # M5 is in PICK_EXCLUDED_MARKET_IDS; this test uses M5 as an arbitrary
    # signal for the upsert→pick→settle e2e flow. Restore to (31,) to preserve intent.
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_papertrade_schema(conn)
        conn.execute(
            """
            INSERT INTO fixtures_results (
                fixture_id, league_id, season, kickoff_utc, home_team, away_team,
                status, goals_home, goals_away, updated_at_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                7001,
                78,
                2025,
                "2026-02-07T19:30:00Z",
                "Team A",
                "Team B",
                "NS",
                None,
                None,
                "2026-02-01T00:00:00Z",
            ),
        )
        _insert_signal(
            conn=conn,
            snapshot_date="2026-02-07",
            fixture_id=7001,
            market_id=5,
            market_name="Goals Over/Under",
            selection="Over 2.5",
            odd_exec=2.0,
            edge=0.12,
            ev_market=0.10,
            p_ref_novig=0.50,
        )
        conn.commit()

    pick_response = await api_client.post(
        "/papertrade/pick",
        json={"market_id": 5, "min_edge": 0, "min_ev": 0, "limit": 3},
        headers=headers,
    )
    assert pick_response.status_code == 200, pick_response.text
    assert pick_response.json()["picked_rows_inserted"] >= 1

    bets_response = await api_client.get("/papertrade/bets", params={"result": "pending"}, headers=headers)
    assert bets_response.status_code == 200, bets_response.text
    pending_items = bets_response.json()["items"]
    assert len(pending_items) >= 1
    pending_fixture_id = int(pending_items[0]["fixture_id"])

    upsert_payload = {
        "items": [
            {
                "fixture_id": pending_fixture_id,
                "status": "FT",
                "goals_home": 2,
                "goals_away": 1,
                "kickoff_utc": "2026-02-07T19:30:00Z",
            }
        ]
    }
    upsert_response = await api_client.post(
        "/papertrade/fixtures-results",
        json=upsert_payload,
        headers=headers,
    )
    assert upsert_response.status_code == 200, upsert_response.text
    assert upsert_response.json() == {"upserted": 1}

    upsert_response_2 = await api_client.post(
        "/papertrade/fixtures-results",
        json=upsert_payload,
        headers=headers,
    )
    assert upsert_response_2.status_code == 200, upsert_response_2.text
    assert upsert_response_2.json() == {"upserted": 1}

    with sqlite3.connect(db_path) as conn:
        fixture_rows = conn.execute(
            "SELECT COUNT(*) FROM fixtures_results WHERE fixture_id = ?",
            (pending_fixture_id,),
        ).fetchone()[0]
        assert fixture_rows == 1
        fixture_after = conn.execute(
            """
            SELECT status, goals_home, goals_away, kickoff_utc, updated_at_utc
            FROM fixtures_results
            WHERE fixture_id = ?
            """,
            (pending_fixture_id,),
        ).fetchone()
        assert fixture_after is not None
        assert fixture_after[0] == "FT"
        assert fixture_after[1] == 2
        assert fixture_after[2] == 1
        assert fixture_after[3] is not None
        assert isinstance(fixture_after[4], str) and fixture_after[4].endswith("Z")

    # Mark bets as executed so settlement can proceed
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE paper_bets SET execution_status = 'executed' WHERE execution_status = 'pending_execution'")
        conn.commit()

    settle_response = await api_client.post("/papertrade/settle", headers=headers)
    assert settle_response.status_code == 200, settle_response.text
    assert settle_response.json()["settled_count"] >= 1

    with sqlite3.connect(db_path) as conn:
        bet_after = conn.execute(
            """
            SELECT result, roi, settled_at_utc
            FROM paper_bets
            WHERE fixture_id = ?
            """,
            (pending_fixture_id,),
        ).fetchone()
        assert bet_after is not None
        assert bet_after[0] in (0, 1)
        assert bet_after[1] is not None
        assert isinstance(bet_after[2], str) and bet_after[2].endswith("Z")

    summary_response = await api_client.get("/papertrade/summary", headers=headers)
    assert summary_response.status_code == 200, summary_response.text
    summary = summary_response.json()
    assert summary["wins"] + summary["losses"] >= 1
    assert summary["pending"] == 0


@pytest.mark.anyio
async def test_fixtures_results_upsert_rejects_ft_without_goals(monkeypatch, tmp_path, api_client):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "papertrade_upsert_invalid.db"))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    response = await api_client.post(
        "/papertrade/fixtures-results",
        json={"items": [{"fixture_id": 9001, "status": "FT"}]},
        headers=headers,
    )
    assert response.status_code == 422, response.text


@pytest.mark.anyio
async def test_fixtures_results_upsert_non_final_forces_goals_null(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_upsert_non_final_goals_null.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_papertrade_schema(conn)
        conn.execute(
            """
            INSERT INTO fixtures_results (
                fixture_id, league_id, season, kickoff_utc, home_team, away_team,
                status, goals_home, goals_away, updated_at_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                7101,
                78,
                2025,
                "2026-02-07T19:30:00Z",
                "Team A",
                "Team B",
                "NS",
                None,
                None,
                "2026-02-01T00:00:00Z",
            ),
        )
        conn.commit()

    response = await api_client.post(
        "/papertrade/fixtures-results",
        json={
            "items": [
                {
                    "fixture_id": 7101,
                    "status": "NS",
                    "goals_home": 4,
                    "goals_away": 3,
                    "kickoff_utc": "2026-02-07T19:30:00Z",
                }
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"upserted": 1}

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT status, goals_home, goals_away
            FROM fixtures_results
            WHERE fixture_id = ?
            """,
            (7101,),
        ).fetchone()

    assert row is not None
    assert row[0] == "NS"
    assert row[1] is None
    assert row[2] is None


@pytest.mark.anyio
async def test_fixtures_results_upsert_requires_auth(monkeypatch, tmp_path, api_client):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "papertrade_upsert_noauth.db"))

    response = await api_client.post(
        "/papertrade/fixtures-results",
        json={
            "items": [
                {
                    "fixture_id": 8001,
                    "status": "NS",
                    "goals_home": None,
                    "goals_away": None,
                    "kickoff_utc": None,
                }
            ]
        },
    )
    assert response.status_code == 401, response.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/papertrade/pick", {"market_id": 5, "min_edge": 0, "min_ev": 0, "limit": 1}),
        ("/papertrade/settle", None),
        (
            "/papertrade/fixtures-results",
            {"items": [{"fixture_id": 7001, "status": "FT", "goals_home": 1, "goals_away": 0}]},
        ),
    ],
)
async def test_papertrade_mutating_endpoints_require_admin(
    monkeypatch,
    tmp_path,
    api_client,
    path: str,
    payload: dict | None,
):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "papertrade_upsert_requires_admin.db"))
    token = _register_and_login_token(monkeypatch, admin=False)
    headers = {"Authorization": f"Bearer {token}"}

    if payload is None:
        response = await api_client.post(path, headers=headers)
    else:
        response = await api_client.post(path, json=payload, headers=headers)

    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "Requiere permisos de administrador"


@pytest.mark.anyio
async def test_fixtures_results_upsert_returns_422_when_fixture_is_missing(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_upsert_missing_fixture.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_papertrade_schema(conn)
        conn.execute(
            """
            INSERT INTO fixtures_results (
                fixture_id, league_id, season, kickoff_utc, home_team, away_team,
                status, goals_home, goals_away, updated_at_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                7001,
                78,
                2025,
                "2026-02-07T19:30:00Z",
                "Team A",
                "Team B",
                "NS",
                None,
                None,
                "2026-02-01T00:00:00Z",
            ),
        )
        conn.commit()

    response = await api_client.post(
        "/papertrade/fixtures-results",
        json={
            "items": [
                {
                    "fixture_id": 999999,
                    "status": "FT",
                    "goals_home": 1,
                    "goals_away": 0,
                    "kickoff_utc": "2026-02-07T19:30:00Z",
                }
            ]
        },
        headers=headers,
    )
    assert response.status_code == 422, response.text
    data = response.json()
    assert "detail" in data
    assert "missing_fixture_ids" in data["detail"]
    assert data["detail"]["missing_fixture_ids"] == [999999]
