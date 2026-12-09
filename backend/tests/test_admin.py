"""Admin panel: who is an admin, the admin endpoints, blocking users."""
import time

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from agent_tester import auth, config, llm, vault
from agent_tester.agents.mock import mock_agents
from agent_tester.auth import claims_to_user
from agent_tester.config import Settings
from agent_tester.dummy_bot import create_bot

TARGET = {"name": "MAJU Helper", "url": "http://127.0.0.1:8001/chat", "session_mode": "session_id"}
EMAILS = {"boss": "Boss@Example.com", "alice": "alice@example.com", "fake": "boss@example.com"}
PROVIDERS = {"fake": "password"}     # an email/password account claiming the admin's email


class FakeVerifier:
    def verify(self, token):
        return {"uid": token, "email": EMAILS.get(token), "email_verified": token != "fake",
                "firebase": {"sign_in_provider": PROVIDERS.get(token, "google.com")}}


def H(uid):
    return {"Authorization": f"Bearer {uid}"}


def test_settings_accept_comma_separated_admins():
    s = Settings(_env_file=None, admin_emails="Boss@Example.com, x@y.com", admin_uids="u1")
    assert s.admin_emails == ["boss@example.com", "x@y.com"] and s.admin_uids == ["u1"]


def test_who_is_admin():
    s = Settings(_env_file=None, admin_emails="boss@example.com", admin_uids="root",
                 require_verified_email_for=[])
    g = lambda uid, email, ver, prov: claims_to_user(  # noqa: E731
        {"uid": uid, "email": email, "email_verified": ver, "firebase": {"sign_in_provider": prov}}, s)
    assert g("a", "Boss@example.com", True, "google.com").is_admin
    assert g("a", "boss@example.com", False, "github.com").is_admin          # GitHub vouches
    assert not g("a", "boss@example.com", False, "password").is_admin       # unverified: no
    assert not g("a", "alice@example.com", True, "google.com").is_admin
    assert g("root", None, False, "custom").is_admin


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.com")
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL_FOR", "[]")
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()
    from agent_tester.api import create_app, get_key_checker
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    app.dependency_overrides[get_key_checker] = lambda: (lambda p, k: llm.KeyCheck(status="valid", message="ok"))
    with TestClient(app) as c:
        app.state.runs.transport = httpx.ASGITransport(app=create_bot(False))
        app.state.runs.agent_builder = lambda conn, uid, cfg, budget: mock_agents(budget)
        for u in ("boss", "alice", "fake"):
            c.post("/auth/session", headers=H(u))
        yield c
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()


def alice_runs_once(c):
    c.put("/keys/groq", json={"api_key": "gsk_" + "a" * 44}, headers=H("alice"))
    body = {"target": TARGET, "authorized": True, "generator_provider": "groq", "judge_provider": "groq"}
    run_id = c.post("/runs", json=body, headers=H("alice")).json()["run_id"]
    for _ in range(200):
        if c.get(f"/runs/{run_id}", headers=H("alice")).json()["status"] not in ("QUEUED", "RUNNING"):
            return run_id
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_me_says_who_is_admin(client):
    assert client.get("/me", headers=H("boss")).json()["is_admin"] is True
    assert client.get("/me", headers=H("alice")).json()["is_admin"] is False
    assert client.get("/me", headers=H("fake")).json()["is_admin"] is False


def test_admin_endpoints_need_admin(client):
    for path in ("/admin/stats", "/admin/users", "/admin/runs"):
        assert client.get(path, headers=H("alice")).status_code == 403
        assert client.get(path, headers=H("fake")).status_code == 403
        assert client.get(path).status_code == 401
        assert client.get(path, headers=H("boss")).status_code == 200


def test_admin_sees_everything_but_keys(client):
    run_id = alice_runs_once(client)
    stats = client.get("/admin/stats", headers=H("boss")).json()
    assert stats["users"] == 3 and stats["runs"] == 1 and stats["verdicts"] == {"FAIL": 1}
    assert len(stats["runs_per_day"]) == 14 and stats["runs_per_day"][-1]["runs"] == 1
    users = {u["uid"]: u for u in client.get("/admin/users", headers=H("boss")).json()}
    assert users["alice"]["runs"] == 1 and users["alice"]["key_providers"] == ["groq"]
    text = client.get("/admin/users", headers=H("boss")).text
    assert "gsk_" not in text                                     # never the key itself
    runs = client.get("/admin/runs", headers=H("boss")).json()
    assert runs[0]["run_id"] == run_id and runs[0]["email"] == "alice@example.com"
    assert client.get(f"/admin/runs/{run_id}/report", headers=H("boss")).json()["overall_verdict"] == "FAIL"
    assert client.get("/admin/runs?status_filter=CANCELLED", headers=H("boss")).json() == []


def test_block_and_unblock(client):
    r = client.post("/admin/users/alice/block", json={"blocked": True}, headers=H("boss"))
    assert r.status_code == 200 and r.json()["disabled"] is True
    assert client.get("/me", headers=H("alice")).status_code == 403
    assert client.get("/runs", headers=H("alice")).json()["detail"].startswith("Your account has been blocked")
    assert client.post("/admin/users/boss/block", json={"blocked": True}, headers=H("boss")).status_code == 409
    assert client.post("/admin/users/nobody/block", json={"blocked": True}, headers=H("boss")).status_code == 404
    client.post("/admin/users/alice/block", json={"blocked": False}, headers=H("boss"))
    assert client.get("/me", headers=H("alice")).status_code == 200
