import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from datetime import timedelta, datetime
import sqlite3

import jwt
import pandas as pd
import pytest
from fastapi import HTTPException

from backend import utils


# -------------------------------------------------------------------
#  Helpers internos para crear DBs temporales
# -------------------------------------------------------------------


def _setup_cache_db(tmp_path, monkeypatch):
    """
    Crea una DB SQLite temporal con tabla 'cache'
    y redirige utils.DATABASE_PATH a ese archivo.
    """
    db_path = tmp_path / "cache_test.db"
    monkeypatch.setattr(utils, "DATABASE_PATH", str(db_path), raising=False)

    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE cache (
            key TEXT PRIMARY KEY,
            data TEXT,
            timestamp REAL
        )
        """
    )
    conn.commit()
    conn.close()
    return db_path


def _setup_bets_db(tmp_path, monkeypatch):
    """
    Crea una DB SQLite temporal con tabla 'bets'
    y redirige utils.DATABASE_PATH a ese archivo.
    """
    db_path = tmp_path / "bets_test.db"
    monkeypatch.setattr(utils, "DATABASE_PATH", str(db_path), raising=False)

    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE bets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT,
            equipo1 TEXT,
            equipo2 TEXT,
            fecha TEXT,
            market TEXT,
            odds REAL,
            probability REAL,
            bet_size REAL,
            result TEXT,
            reason TEXT,
            precision REAL,
            roi REAL
        )
        """
    )
    conn.commit()
    conn.close()
    return db_path


# -------------------------------------------------------------------
#  Tests de JWT
# -------------------------------------------------------------------


def test_crear_y_verificar_token_jwt_ok():
    """
    Debe crear un token válido y luego verificarlo correctamente.
    """
    token = utils.crear_token_jwt(
        {"sub": "test@example.com"},
        expires_delta=timedelta(minutes=5),
    )

    payload = utils.verificar_token_jwt(token)
    assert payload["sub"] == "test@example.com"


def test_verificar_token_jwt_sin_sub_lanza_401():
    """
    Si el token no tiene 'sub', debe lanzar HTTP 401.
    """
    token = jwt.encode({}, utils.SECRET_KEY, algorithm=utils.ALGORITHM)

    with pytest.raises(HTTPException) as exc:
        utils.verificar_token_jwt(token)

    assert exc.value.status_code == 401
    assert "falta 'sub'" in exc.value.detail


def test_verificar_token_jwt_invalido_lanza_401():
    """
    Si el token es basura, debe lanzar HTTP 401.
    """
    with pytest.raises(HTTPException) as exc:
        utils.verificar_token_jwt("token_totalmente_invalido")

    assert exc.value.status_code == 401


# -------------------------------------------------------------------
#  Tests de cache SQLite
# -------------------------------------------------------------------


def test_cache_set_and_get_ok(tmp_path, monkeypatch):
    """
    set_cached_data y get_cached_data deben escribir y leer correctamente
    desde la tabla cache en una DB temporal.
    """
    _setup_cache_db(tmp_path, monkeypatch)

    data_in = {"foo": "bar", "n": 123}
    utils.set_cached_data("test_key", data_in)

    data_out = utils.get_cached_data("test_key", max_age=999999)
    assert data_out == data_in


# -------------------------------------------------------------------
#  Tests de bets + get_bet_history
# -------------------------------------------------------------------


def test_save_bet_and_get_bet_history(tmp_path, monkeypatch):
    """
    save_bet debe insertar en la tabla bets y get_bet_history
    debe devolver un DataFrame no vacío.
    """
    _setup_bets_db(tmp_path, monkeypatch)

    utils.save_bet(
        match_id="M-TEST",
        equipo1="Local",
        equipo2="Visitante",
        market="1X2",
        odds=2.0,
        probability=0.6,
        bet_size=100.0,
        result="win",
        reason="test unitario",
        precision=0.9,
    )

    df = utils.get_bet_history()
    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    assert "match_id" in df.columns
    assert df.iloc[0]["match_id"] == "M-TEST"


# -------------------------------------------------------------------
#  Test simple de log_verbose
# -------------------------------------------------------------------


def test_log_verbose_devuelve_mensaje_formateado(tmp_path, monkeypatch, capsys):
    """
    log_verbose debe devolver un string que incluya el mensaje
    y no explotar aunque la tabla logs no exista.
    """
    # Redirigimos DATABASE_PATH a una DB inexistente/temporal
    db_path = tmp_path / "logs_test.db"
    monkeypatch.setattr(utils, "DATABASE_PATH", str(db_path), raising=False)

    msg = utils.log_verbose("mensaje de prueba", level="DEBUG")

    # Chequeamos que el mensaje devuelto contiene el texto original
    assert "mensaje de prueba" in msg

    # Opcional: verificar que algo se imprimió en consola
    captured = capsys.readouterr()
    assert "mensaje de prueba" in captured.out
