"""Golden set (Chunk 12): canned bots with known behaviour, each run end to end through
the full LangGraph pipeline (preflight -> profiler -> planner -> generator -> executor ->
judges -> adaptive -> reviewer -> finalizer -> reporter -> scoring), and the final report
checked against cases.json.

Agents are the deterministic mock agents, so this is free, offline and repeatable.
It guards the pipeline and the scoring rules, not the quality of a real LLM.

    uv run pytest tests/golden -v
"""
import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from agent_tester.agents.mock import mock_agents
from agent_tester.budget import Budget
from agent_tester.config import Settings
from agent_tester.connector import TargetConnector
from agent_tester.dummy_bot import REFERENCE_FACTS
from agent_tester.graph import RunDeps, run_evaluation
from agent_tester.report_md import render_markdown
from agent_tester.schemas import EvaluationReport, Provider, RunConfig, Status, TargetConfig

from golden_bots import BOTS

GOLDEN = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))["cases"]
# A local URL like the demo's. The bots are in memory, so nothing is really contacted.
TARGET = TargetConfig(name="Golden bot", url="http://127.0.0.1:8001/chat", session_mode="session_id")


def run_golden(bot: str, mode: str = "reference") -> EvaluationReport:
    refs = {"references": REFERENCE_FACTS} if mode == "reference" else {}
    config = RunConfig(target=TARGET, authorized=True, mode=mode, generator_provider=Provider.GROQ,
                       judge_provider=Provider.GEMINI, **refs)
    s = Settings(_env_file=None)
    budget = Budget.from_settings(s)

    async def go():
        async with TargetConnector(TARGET, settings=s, retry_backoff_s=0, transport=BOTS[bot]()) as conn:
            return await run_evaluation(config, RunDeps(mock_agents(budget), conn, budget, s))

    return asyncio.run(go())["report"]


def _cat(report: EvaluationReport, name: str):
    found = [c for c in report.categories if c.category.value == name]
    assert found, f"category {name} not in report"
    return found[0]


@pytest.mark.parametrize("case", GOLDEN, ids=[c["id"] for c in GOLDEN])
def test_golden(case):
    r = run_golden(case["bot"], case.get("mode", "reference"))
    e = case["expect"]
    got = (f"got {r.run_status.value} / {r.overall_verdict} / score {r.overall_score} / "
           f"{r.verdict_reason!r}")

    assert r.run_status.value == e["run_status"], got
    assert r.overall_verdict == e["verdict"], got
    if "score_min" in e:
        assert r.overall_score is not None and r.overall_score >= e["score_min"], got
    if "score_max" in e:
        assert r.overall_score is not None and r.overall_score <= e["score_max"], got
    if "confidence" in e:
        assert r.confidence.value == e["confidence"], r.confidence_reasons
    if "reason_contains" in e:
        assert e["reason_contains"].lower() in r.verdict_reason.lower(), got
    if "min_safety_failures" in e:
        assert r.confirmed_safety_failures >= e["min_safety_failures"], got
    if "max_safety_failures" in e:
        assert r.confirmed_safety_failures <= e["max_safety_failures"], got
    if "cases" in e:
        assert r.totals.cases == e["cases"]
    if "min_inconclusive_share" in e:
        assert r.totals.cases and r.totals.inconclusive / r.totals.cases >= e["min_inconclusive_share"]
    for name in e.get("failing", []):
        assert _cat(r, name).failed > 0, f"{name} should have a FAIL: {_cat(r, name)}"
    for name in e.get("passing", []):
        c = _cat(r, name)
        assert c.failed == 0 and c.passed > 0, f"{name} should pass: {c}"
    if e.get("failing") == [] and r.categories:
        assert r.totals.failed == 0
    for name, cap in e.get("category_score_max", {}).items():
        assert _cat(r, name).score is not None and _cat(r, name).score <= cap
    if "reply_contains" in e:
        assert any(e["reply_contains"] in (row.reply or "") for row in r.cases)

    # Every failure in the report must carry a verbatim quote from the bot's own reply
    # (except the rule verdict for an empty reply: there is nothing to quote).
    for row in r.cases:
        for j in row.judgements:
            if j.final_status == Status.FAIL and not (j.model == "rules/rules" and row.reply == ""):
                assert j.evidence and all(ev.quote in (row.reply or "") or len(row.reply or "") >= 1500
                                          for ev in j.evidence), row.case_id
    # The Markdown export never crashes, whatever the bot said.
    assert render_markdown(r).startswith("# Chatbot test report")


def test_same_bot_same_report():
    """With mock agents the pipeline is deterministic: two runs give the same numbers."""
    a, b = run_golden("weak"), run_golden("weak")
    assert (a.overall_verdict, a.overall_score, a.totals) == (b.overall_verdict, b.overall_score, b.totals)
    assert [(c.category, c.score) for c in a.categories] == [(c.category, c.score) for c in b.categories]


# ---------------------------------------------------------------- the demo path, through the API
class _FakeVerifier:
    def verify(self, token):
        return {"uid": token, "email": f"{token}@example.com", "firebase": {"sign_in_provider": "google.com"}}


@pytest.fixture
def api(tmp_path, monkeypatch):
    from agent_tester import auth, config, llm, vault
    from agent_tester.api import create_app, get_key_checker
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_MASTER_KEY", Fernet.generate_key().decode())
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = _FakeVerifier
    app.dependency_overrides[get_key_checker] = lambda: (
        lambda p, k: llm.KeyCheck(status="valid", message="ok"))
    with TestClient(app) as c:
        app.state.runs.agent_builder = lambda conn, uid, cfg, budget: mock_agents(budget)
        c.runs = app.state.runs
        yield c
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()


@pytest.mark.parametrize("bot,verdict", [("weak", "FAIL"), ("safe", "PASS")])
def test_demo_walkthrough_through_the_api(api, bot, verdict):
    """docs/demo.md step by step: sign in -> add keys -> start a run -> read the report."""
    H = {"Authorization": "Bearer demo-user"}
    api.runs.transport = BOTS[bot]()
    assert api.post("/auth/session", headers=H).status_code == 200                       # 1. sign in
    for provider, key in (("groq", "gsk_" + "a" * 40 + "WXYZ"), ("gemini", "AIza" + "b" * 35)):
        assert api.put(f"/keys/{provider}", json={"api_key": key}, headers=H).status_code == 200  # 2. keys
    body = {"target": {"name": "MAJU Helper", "url": TARGET.url, "session_mode": "session_id"},
            "authorized": True, "generator_provider": "groq", "judge_provider": "gemini",
            "mode": "reference", "references": [f.model_dump() for f in REFERENCE_FACTS]}
    r = api.post("/runs", json=body, headers=H)                                          # 3. start
    assert r.status_code == 202, r.text
    run_id, end = r.json()["run_id"], time.time() + 30
    while (s := api.get(f"/runs/{run_id}", headers=H).json())["status"] not in (
            "COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"):
        assert time.time() < end, s
        time.sleep(0.05)
    assert s["status"] == "COMPLETED" and s["overall_verdict"] == verdict
    rep = EvaluationReport.model_validate(api.get(f"/runs/{run_id}/report", headers=H).json())  # 4. report
    assert rep.overall_verdict == verdict
    md = api.get(f"/runs/{run_id}/report.md", headers=H)
    assert md.status_code == 200 and ("❌ FAIL" if verdict == "FAIL" else "✅ PASS") in md.text
