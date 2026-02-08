import pytest

from backend.config import validate_runtime_config


def test_validate_runtime_config_raises_when_secret_missing(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError):
        validate_runtime_config()


def test_validate_runtime_config_ok_when_secret_present(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    validate_runtime_config()
