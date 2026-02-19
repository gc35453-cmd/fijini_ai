import pytest

from backend.config import validate_runtime_config


def test_validate_runtime_config_raises_for_obvious_default_secret_key(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "change_me")
    with pytest.raises(RuntimeError, match="change_me"):
        validate_runtime_config()
