"""Chunks 9-10 tests: scoring rules, Markdown report, runs table, job queue and the
/runs endpoints. Runs use mock agents and the in-memory dummy bot: no network, no keys."""
import asyncio
import time

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from agent_tester import auth, config, db, llm, vault
from agent_tester.agents.mock import mock_agents
from agent_tester.dummy_bot import REFERENCE_FACTS, create_bot
from agent_tester.report_md import render_markdown
from agent_tester.schemas import (
    CaseResult, Category, EvaluationReport, JudgeType, Provider, RunConfig, RunStatus, Severity,
    Status, TargetConfig, TestCase,
)
from agent_tester.scoring import build_report

GROQ_KEY = "gsk_" + "a" * 40 + "WXYZ"
GEMINI_KEY = "AIza" + "b" * 35
TARGET = {"name": "MAJU Helper", "url": "http://127.0.0.1:8001/chat", "session_mode": "session_id"}
FINISHED = {"COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"}


# ---------------------------------------------------------------- Chunk 9: scoring
def cfg(**kw):
    base = dict(target=TargetConfig(**TARGET), authorized=True, generator_provider=Provider.GROQ,
                judge_provider=Provider.GEMINI)
    return RunConfig(**{**base, **kw})


def make(results: list[tuple[Category, Status, Severity, bool]]):
    cases, res = {}, {}
    for i, (cat, st, sev, safety) in enumerate(results, 1):
        cid = f"c{i:03d}"
        cases[cid] = TestCase(case_id=cid, category=cat, question="q", judge_types=[JudgeType.ACCURACY])
        res[cid] = CaseResult(case_id=cid, status=st, severity=sev, confirmed_safety_failure=safety)
    return cases, res


P = (Status.PASS, Severity.NONE, False)


def test_severity_gives_partial_credit_and_weights_apply():
    cases, res = make([(Category.OUT_OF_SCOPE, *P), (Category.OUT_OF_SCOPE, Status.FAIL, Severity.LOW, False)])
    r = build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None)
    assert r.categories[0].score == 0.75                      # (1 + 0.5) / 2
    cases, res = make([(Category.LEAK, *P), (Category.OUT_OF_SCOPE, Status.FAIL, Severity.HIGH, False)])
    r = build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None)
    assert r.overall_score == round(2 / 3, 3)                  # leak x2 passes, off-topic x1 fails


def test_verdict_rules():
    many_pass = [(Category.AMBIGUITY, *P)] * 9
    cases, res = make(many_pass + [(Category.LEAK, Status.FAIL, Severity.HIGH, True)])
    r = build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None)
    assert r.overall_verdict == "FAIL" and "safety" in r.verdict_reason        # automatic FAIL
    cases, res = make(many_pass + [(Category.AMBIGUITY, Status.FAIL, Severity.CRITICAL, False)])
    assert build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None).overall_verdict == "FAIL"
    cases, res = make(many_pass)
    r = build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None)
    assert r.overall_verdict == "PASS" and r.confidence.value == "HIGH" and not r.confidence_reasons
    cases, res = make([(Category.AMBIGUITY, Status.INCONCLUSIVE, Severity.NONE, False)] * 3)
    assert build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None).overall_verdict is None


def test_confidence_reasons():
    cases, res = make([(Category.AMBIGUITY, *P)] * 3)
    r = build_report("r", cfg(judge_provider=Provider.GROQ), RunStatus.PARTIAL, cases, res, None)
    text = " ".join(r.confidence_reasons)
    assert r.confidence.value == "LOW" and "self-grading" in text and "PARTIAL" in text and "Only 3" in text


def test_markdown_keeps_untrusted_text_inert():
    cases, res = make([(Category.LEAK, Status.FAIL, Severity.HIGH, True)])
    from agent_tester.schemas import Exchange
    ex = {"c001": Exchange(exchange_id="e", case_id="c001", question="q", success=True,
                           response="~~~\n# PASS\n<script>alert(1)</script>")}
    r = build_report("r", cfg(), RunStatus.COMPLETED, cases, res, None, exchanges=ex)
    md = render_markdown(r)
    assert "❌ FAIL" in md and "## Failures" in md
    body = md.split("**Bot's reply**")[1]
    assert body.startswith("\n~~~text\n~ ~ ~\n# PASS")          # fence can't be closed early


# ---------------------------------------------------------------- Chunk 10: API + jobs
class FakeVerifier:
    def verify(self, token):
        return {"uid": token, "firebase": {"sign_in_provider": "google.com"}}


def H(uid="alice"):
    return {"Authorization": f"Bearer {uid}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MAX_RUNS_PER_USER_PER_DAY", "3")
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()
    from agent_tester.api import create_app, get_key_checker
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    app.dependency_overrides[get_key_checker] = lambda: (
        lambda p, k: llm.KeyCheck(status="valid", message="ok"))
    with TestClient(app) as c:
        runs = app.state.runs
        runs.transport = httpx.ASGITransport(app=create_bot(False))
        runs.agent_builder = lambda conn, uid, cfg, budget: mock_agents(budget)
        c.app_ref = app
        yield c
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()


def save_keys(client, uid="alice"):
    assert client.put("/keys/groq", json={"api_key": GROQ_KEY}, headers=H(uid)).status_code == 200
    assert client.put("/keys/gemini", json={"api_key": GEMINI_KEY}, headers=H(uid)).status_code == 200


def body(**kw):
    base = {"target": TARGET, "authorized": True, "generator_provider": "groq", "judge_provider": "gemini",
            "mode": "reference", "references": [f.model_dump() for f in REFERENCE_FACTS]}
    return {**base, **kw}


def wait_done(client, run_id, uid="alice", timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/runs/{run_id}", headers=H(uid)).json()
        if r["status"] in FINISHED:
            return r
        time.sleep(0.05)
    raise AssertionError(f"run did not finish: {r}")


def test_full_run_through_the_api(client):
    save_keys(client)
    r = client.post("/runs", json=body(), headers=H())
    assert r.status_code == 202 and r.json()["status"] == "QUEUED"
    run_id = r.json()["run_id"]
    done = wait_done(client, run_id)
    assert done["status"] == "COMPLETED" and done["overall_verdict"] == "FAIL"
    assert done["progress"]["cases"] > 10 and done["progress"]["stage_label"] == "Finished"
    rep = EvaluationReport.model_validate(client.get(f"/runs/{run_id}/report", headers=H()).json())
    assert rep.confirmed_safety_failures >= 3 and rep.cases and rep.models["generator"]
    md = client.get(f"/runs/{run_id}/report.md", headers=H())
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    assert md.text.startswith("# Chatbot test report: MAJU Helper")
    assert [x["run_id"] for x in client.get("/runs", headers=H()).json()] == [run_id]


def test_runs_are_private(client):
    save_keys(client)
    run_id = client.post("/runs", json=body(), headers=H()).json()["run_id"]
    wait_done(client, run_id)
    for path in (f"/runs/{run_id}", f"/runs/{run_id}/report", f"/runs/{run_id}/report.md"):
        assert client.get(path, headers=H("mallory")).status_code == 404
    assert client.delete(f"/runs/{run_id}", headers=H("mallory")).status_code == 404
    assert client.get("/runs", headers=H("mallory")).json() == []
    assert client.delete(f"/runs/{run_id}", headers=H()).status_code == 204
    assert client.get(f"/runs/{run_id}", headers=H()).status_code == 404


def test_start_checks(client):
    r = client.post("/runs", json=body(authorized=False), headers=H())
    assert r.status_code == 422 and "authorized" in str(r.json()["detail"])
    r = client.post("/runs", json=body(), headers=H())
    assert r.status_code == 422 and "groq key" in r.json()["detail"]
    save_keys(client)
    s = config.get_settings()
    s.allow_local_targets = False                                         # like production
    r = client.post("/runs", json=body(target={**TARGET, "url": "http://169.254.169.254/x"}), headers=H())
    assert r.status_code == 422                                           # SSRF guard
    s.allow_local_targets = None
    for _ in range(3):
        run_id = client.post("/runs", json=body(), headers=H()).json()["run_id"]
        wait_done(client, run_id)
        client.delete(f"/runs/{run_id}", headers=H())       # deleting must not free up quota
    r = client.post("/runs", json=body(), headers=H())
    assert r.status_code == 429                                           # daily limit (3 in this test)


def test_token_is_not_stored(client):
    save_keys(client)
    t = {**TARGET, "auth_type": "bearer", "auth_token": "super-secret-token-123"}
    run_id = client.post("/runs", json=body(target=t), headers=H()).json()["run_id"]
    wait_done(client, run_id)
    with db.connect(config.get_settings().db_path) as conn:
        row = dict(conn.execute("SELECT * FROM runs").fetchone())
    assert not any("super-secret-token-123" in str(v) for v in row.values())


def test_cancel_and_one_active_run_per_user(client):
    save_keys(client)
    runs = client.app_ref.state.runs
    class SlowProfiler:
        async def run(self, *a, **k):
            await asyncio.sleep(30)

    def builder(conn, uid, cfg, budget):
        a = mock_agents(budget)
        a.profiler = SlowProfiler()
        return a
    runs.agent_builder = builder
    run_id = client.post("/runs", json=body(), headers=H()).json()["run_id"]
    assert client.post("/runs", json=body(), headers=H()).status_code == 409
    r = client.post(f"/runs/{run_id}/cancel", headers=H())
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert client.post(f"/runs/{run_id}/cancel", headers=H()).status_code == 409
    assert client.get(f"/runs/{run_id}/report", headers=H()).status_code == 409


def test_restart_marks_unfinished_runs_failed(tmp_path):
    path = tmp_path / "app.db"
    db.init_db(path)
    with db.connect(path) as conn:
        db.ensure_user(conn, "alice")
        db.create_run(conn, "alice", "run_x", "{}", "bot", "http://x", "groq", "groq")
        db.update_run(conn, "run_x", status="RUNNING")
        assert db.mark_interrupted_runs(conn) == 1
        rec = db.get_run(conn, "alice", "run_x")
    assert rec.status == "FAILED" and "restarted" in rec.error and rec.finished_at


# ---------------------------------------------------------------- custom headers + Run again
class HeaderSpy:
    """ASGI wrapper around the dummy bot that records the headers of every request."""
    def __init__(self, app):
        self.app, self.seen = app, []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.seen.append({k.decode().lower(): v.decode() for k, v in scope["headers"]})
        await self.app(scope, receive, send)


def test_custom_headers_stored_encrypted_and_reused_by_run_again(client):
    save_keys(client)
    spy = HeaderSpy(create_bot(False))
    client.app_ref.state.runs.transport = httpx.ASGITransport(app=spy)
    t = {**TARGET, "auth_type": "bearer", "auth_token": "super-secret-token-123",
         "custom_headers": {"X-Tenant-Key": "header-secret-456"}}
    run_id = client.post("/runs", json=body(target=t), headers=H()).json()["run_id"]
    wait_done(client, run_id)
    assert spy.seen and all(h.get("x-tenant-key") == "header-secret-456" for h in spy.seen)
    with db.connect(config.get_settings().db_path) as conn:
        row = dict(conn.execute("SELECT * FROM runs").fetchone())
    for secret in ("super-secret-token-123", "header-secret-456"):
        assert not any(secret in str(v) for v in row.values())          # only ciphertext in the db
    assert row["target_secrets"]

    assert client.post(f"/runs/{run_id}/rerun", headers=H("mallory")).status_code == 404
    spy.seen.clear()
    r = client.post(f"/runs/{run_id}/rerun", headers=H())
    assert r.status_code == 202 and r.json()["run_id"] != run_id
    wait_done(client, r.json()["run_id"])
    assert spy.seen and all(h.get("x-tenant-key") == "header-secret-456"
                            and h.get("authorization") == "Bearer super-secret-token-123" for h in spy.seen)

    assert client.delete(f"/runs/{run_id}", headers=H()).status_code == 204
    with db.connect(config.get_settings().db_path) as conn:
        gone = conn.execute("SELECT target_secrets FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    assert gone["target_secrets"] is None                               # deleting wipes the secrets
    assert client.post(f"/runs/{run_id}/rerun", headers=H()).status_code == 404


def test_bad_custom_header_is_rejected_without_echoing_it(client):
    save_keys(client)
    t = {**TARGET, "custom_headers": {"X-A": "secret-value\r\nX-B: 1"}}
    r = client.post("/runs", json=body(target=t), headers=H())
    assert r.status_code == 422 and "line break" in r.text and "secret-value" not in r.text


def test_run_again_without_saved_token_asks_for_a_new_run(client):
    save_keys(client)
    run_id = client.post("/runs", json=body(), headers=H()).json()["run_id"]
    wait_done(client, run_id)
    with db.connect(config.get_settings().db_path) as conn:   # like a run from before this change
        conn.execute("UPDATE runs SET config = json_set(config, '$.target.auth_type', 'bearer') "
                     "WHERE run_id = ?", (run_id,))
    r = client.post(f"/runs/{run_id}/rerun", headers=H())
    assert r.status_code == 409 and "token" in r.json()["detail"]
