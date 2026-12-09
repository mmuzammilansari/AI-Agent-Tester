"""Chunk 2 tests. A fake verifier replaces Firebase, so no network or real keys are needed."""
import pytest
from fastapi.testclient import TestClient
from firebase_admin import auth as fb

from agent_tester import auth, config


class FakeVerifier:
    """Accepts tokens named in `tokens`; raises like firebase-admin for the special ones."""
    def __init__(self):
        self.tokens = {
            "alice-token": {"uid": "alice", "email": "alice@example.com", "email_verified": True,
                            "name": "Alice", "firebase": {"sign_in_provider": "google.com"}},
            "bob-token": {"uid": "bob", "email": "bob@example.com", "email_verified": False,
                          "firebase": {"sign_in_provider": "github.com"}},
            "unverified-pw": {"uid": "carol", "email": "c@example.com", "email_verified": False,
                              "firebase": {"sign_in_provider": "password"}},
        }

    def verify(self, token):
        if token == "tok-expired-9f3":
            raise fb.ExpiredIdTokenError("tok-expired-9f3", cause=None)
        if token == "tok-fbdown-9f3":
            raise fb.CertificateFetchError("down", cause=None)
        if token not in self.tokens:
            raise fb.InvalidIdTokenError("bad")
        return self.tokens[token]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))       # throwaway database per test
    config.get_settings.cache_clear()
    from agent_tester.api import create_app
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    with TestClient(app) as c:
        yield c
    config.get_settings.cache_clear()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_health_is_public(client):
    assert client.get("/health").json()["status"] == "ok"


def test_no_token_is_rejected(client):
    r = client.get("/me")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token,code", [("tok-garbage-9f3", 401), ("tok-expired-9f3", 401), ("tok-fbdown-9f3", 503)])
def test_bad_tokens(client, token, code):
    r = client.get("/me", headers=bearer(token))
    assert r.status_code == code
    assert token not in r.text            # never echo the token back


def test_first_login_creates_user_then_me_works(client):
    assert client.get("/me", headers=bearer("alice-token")).status_code == 404
    r = client.post("/auth/session", headers=bearer("alice-token"))
    assert r.status_code == 200 and r.json()["uid"] == "alice"
    me = client.get("/me", headers=bearer("alice-token")).json()
    assert me["email"] == "alice@example.com" and me["provider"] == "google.com"


def test_users_only_see_themselves(client):
    client.post("/auth/session", headers=bearer("alice-token"))
    client.post("/auth/session", headers=bearer("bob-token"))
    assert client.get("/me", headers=bearer("bob-token")).json()["uid"] == "bob"
    assert client.get("/me", headers=bearer("alice-token")).json()["uid"] == "alice"


def test_github_login_allowed_without_verified_email(client):
    assert client.post("/auth/session", headers=bearer("bob-token")).status_code == 200


def test_password_login_needs_verified_email(client):
    assert client.post("/auth/session", headers=bearer("unverified-pw")).status_code == 403


def test_require_owner():
    alice = auth.AuthUser(uid="alice")
    auth.require_owner("alice", alice)
    with pytest.raises(Exception) as e:
        auth.require_owner("bob", alice)
    assert e.value.status_code == 404


def test_missing_firebase_config_gives_clear_error(tmp_path):
    s = config.Settings(_env_file=None, firebase_project_id="p",
                        firebase_credentials_path=str(tmp_path / "nope.json"))
    with pytest.raises(auth.AuthNotConfigured, match="not found"):
        auth.FirebaseVerifier(s)


def test_wrong_project_key_is_rejected(tmp_path):
    key = tmp_path / "key.json"
    key.write_text('{"project_id": "someone-else"}')
    s = config.Settings(_env_file=None, firebase_project_id="mine",
                        firebase_credentials_path=str(key))
    with pytest.raises(auth.AuthNotConfigured, match="someone-else"):
        auth.FirebaseVerifier(s)


def test_credentials_json_is_checked_like_the_file():
    s = config.Settings(_env_file=None, firebase_project_id="mine",
                        firebase_credentials_json='{"project_id": "someone-else"}')
    with pytest.raises(auth.AuthNotConfigured, match="someone-else"):
        auth.FirebaseVerifier(s)
    s = config.Settings(_env_file=None, firebase_project_id="mine", firebase_credentials_json="{not json")
    with pytest.raises(auth.AuthNotConfigured, match="not valid JSON"):
        auth.FirebaseVerifier(s)


def test_verifier_built_once_under_parallel_first_requests(monkeypatch):
    """Regression: three requests at once on first load used to init firebase_admin twice."""
    import threading
    import time
    from agent_tester import auth as auth_mod
    built = []

    class SlowVerifier:
        def __init__(self, settings):
            time.sleep(0.05)
            built.append(1)
    monkeypatch.setattr(auth_mod, "FirebaseVerifier", SlowVerifier)
    auth_mod.get_verifier.cache_clear()
    threads = [threading.Thread(target=auth_mod.get_verifier) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    auth_mod.get_verifier.cache_clear()
    assert len(built) == 1
