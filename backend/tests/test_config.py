import pytest
from pydantic import ValidationError

from agent_tester.config import Settings


def test_defaults_match_spec():
    s = Settings(_env_file=None)
    assert s.max_turns == 30 and s.run_deadline_s == 600
    assert s.max_concurrent_runs == 2 and s.app_env == "dev"


def test_prod_requires_secrets(monkeypatch):
    for name in ("VAULT_MASTER_KEY", "FIREBASE_PROJECT_ID", "FIREBASE_CREDENTIALS_PATH", "FIREBASE_CREDENTIALS_JSON",
                 "FIREBASE_WEB_API_KEY",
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

def test_prod_accepts_credentials_json_instead_of_a_file(monkeypatch):
    s = Settings(_env_file=None, app_env="prod", vault_master_key="k", firebase_project_id="p",
                 app_api_key="a", firebase_credentials_json='{"project_id": "p"}')
    assert s.firebase_service_account() == {"project_id": "p"}


def test_credentials_json_may_be_base64():
    import base64
    b64 = base64.b64encode(b'{"project_id": "p", "private_key": "x"}').decode()
    s = Settings(_env_file=None, firebase_credentials_json=b64)
    assert s.firebase_service_account()["project_id"] == "p"
    assert b64 not in repr(s)                                   # still a secret
