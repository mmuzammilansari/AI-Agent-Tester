"""Shared test setup.

* APP_API_KEY is forced empty, so a real key in your backend/.env doesn't make every
  API test answer 401. Tests of the key check set it themselves.
* The in-memory caches are emptied before each test, so no test sees another's answers.
"""
import pytest

from agent_tester import cache, config


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setenv("APP_API_KEY", "")
    monkeypatch.setenv("JUDGE_RETRY_PAUSE_S", "0")      # no real waiting in tests
    config.get_settings.cache_clear()
    cache.reset()
    yield
    cache.reset()
    config.get_settings.cache_clear()
