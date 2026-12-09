import pytest
from pydantic import ValidationError

from agent_tester.config import Settings


def test_defaults_match_spec():
    s = Settings(_env_file=None)
    assert s.max_turns == 30 and s.run_deadline_s == 600
    assert s.max_concurrent_runs == 2 and s.app_env == "dev"


def test_prod_requires_secrets(monkeypatch):
    for name in ("VAULT_MASTER_KEY", "FIREBASE_PROJECT_ID", "FIREBASE_CREDENTIALS_PATH", "FIREBASE_WEB_API_KEY",
                 "APP_API_KEY"):
        monkeypatch.delenv(name, raising=False)       # a value in the shell must not hide the check
    with pytest.raises(ValidationError) as e:
        Settings(_env_file=None, app_env="prod")
    assert "VAULT_MASTER_KEY" in str(e.value) and "APP_API_KEY" in str(e.value)


def test_secret_not_printed():
    s = Settings(_env_file=None, vault_master_key="topsecret")
    assert "topsecret" not in repr(s) and "topsecret" not in str(s.vault_master_key)


def test_limit_bounds_enforced():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_turns=99)