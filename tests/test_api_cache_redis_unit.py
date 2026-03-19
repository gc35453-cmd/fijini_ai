# tests/test_api_cache_redis_unit.py
"""Unit tests for backend.services.api_cache_redis."""
import time

import fakeredis
import pytest

from backend.services import api_cache_redis as api_cache


@pytest.fixture(autouse=True)
def _inject_fakeredis():
    """Inject a fakeredis client for every test, reset afterwards."""
    client = fakeredis.FakeRedis(decode_responses=True)
    api_cache.set_redis_client(client)
    yield client
    api_cache.reset_redis_client()


# ---------------------------------------------------------------------------
# Key generation
# ---------------------------------------------------------------------------

class TestKeyGeneration:

    def test_same_inputs_produce_same_key(self):
        a = api_cache.make_cache_key("prov", "/path", '{"a":1}')
        b = api_cache.make_cache_key("prov", "/path", '{"a":1}')
        assert a == b

    def test_different_params_produce_different_keys(self):
        a = api_cache.make_cache_key("prov", "/path", '{"a":1}')
        b = api_cache.make_cache_key("prov", "/path", '{"a":2}')
        assert a != b

    def test_key_has_prefix(self):
        key = api_cache.make_cache_key("prov", "/path", '{}')
        assert key.startswith("apicache:")

    def test_normalize_params_sorted(self):
        result = api_cache.normalize_params_json({"z": 1, "a": 2})
        assert result == '{"a":2,"z":1}'


# ---------------------------------------------------------------------------
# Round-trip set / get
# ---------------------------------------------------------------------------

class TestSetGet:

    def test_set_then_get_returns_cached(self):
        api_cache.set_cached_response(
            provider="test", path="/fixtures", params={"id": "1"},
            response={"response": [{"fixture": {"id": 1}}]},
            status_code=200, headers={"x-rate": "99"}, ttl_seconds=300,
        )
        cached = api_cache.get_cached_response(
            provider="test", path="/fixtures", params={"id": "1"},
        )
        assert cached is not None
        assert cached["status_code"] == 200
        assert cached["response"]["response"][0]["fixture"]["id"] == 1
        assert cached["headers"]["x-rate"] == "99"

    def test_get_miss_returns_none(self):
        cached = api_cache.get_cached_response(
            provider="test", path="/missing", params={},
        )
        assert cached is None

    def test_set_overwrites_previous(self):
        kwargs = dict(provider="p", path="/x", params={"k": "v"})
        api_cache.set_cached_response(**kwargs, response={"v": 1}, status_code=200, headers=None, ttl_seconds=60)
        api_cache.set_cached_response(**kwargs, response={"v": 2}, status_code=201, headers=None, ttl_seconds=60)
        cached = api_cache.get_cached_response(**kwargs)
        assert cached["response"]["v"] == 2
        assert cached["status_code"] == 201

    def test_none_headers_stored_as_empty_dict(self):
        api_cache.set_cached_response(
            provider="p", path="/x", params={},
            response={}, status_code=200, headers=None, ttl_seconds=60,
        )
        cached = api_cache.get_cached_response(provider="p", path="/x", params={})
        assert cached["headers"] == {}


# ---------------------------------------------------------------------------
# TTL (native Redis expiry)
# ---------------------------------------------------------------------------

class TestTTL:

    def test_ttl_is_set_on_key(self, _inject_fakeredis):
        client = _inject_fakeredis
        api_cache.set_cached_response(
            provider="p", path="/x", params={"a": "1"},
            response={}, status_code=200, headers=None, ttl_seconds=120,
        )
        params_json = api_cache.normalize_params_json({"a": "1"})
        key = api_cache.make_cache_key("p", "/x", params_json)
        ttl = client.ttl(key)
        assert 0 < ttl <= 120

    def test_minimum_ttl_is_1(self, _inject_fakeredis):
        client = _inject_fakeredis
        api_cache.set_cached_response(
            provider="p", path="/x", params={},
            response={}, status_code=200, headers=None, ttl_seconds=0,
        )
        params_json = api_cache.normalize_params_json({})
        key = api_cache.make_cache_key("p", "/x", params_json)
        # Key should exist (ttl=0 is clamped to 1)
        assert client.exists(key)


# ---------------------------------------------------------------------------
# Graceful degradation (no Redis)
# ---------------------------------------------------------------------------

class TestGracefulDegradation:

    def test_get_returns_none_without_redis(self):
        api_cache.set_redis_client(None)
        assert api_cache.get_cached_response(provider="p", path="/x", params={}) is None

    def test_set_noop_without_redis(self):
        api_cache.set_redis_client(None)
        # Should not raise
        api_cache.set_cached_response(
            provider="p", path="/x", params={},
            response={}, status_code=200, headers=None, ttl_seconds=60,
        )


# ---------------------------------------------------------------------------
# Constants preserved from SQLite version
# ---------------------------------------------------------------------------

class TestConstants:

    def test_provider_constant(self):
        assert api_cache.PROVIDER_API_FOOTBALL == "api_football"

    def test_ttl_defaults(self):
        # Verify env-configurable defaults match the SQLite version
        assert api_cache.TTL_FT_SECONDS == 86400
        assert api_cache.TTL_LIVE_SECONDS == 60
