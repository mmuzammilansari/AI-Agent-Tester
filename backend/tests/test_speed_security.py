"""App key gate, in-memory cache, prompt trimming and many users at once."""
import asyncio
import time

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from agent_tester import auth, cache, config, db, llm, vault
from agent_tester.agents import base as base_mod
from agent_tester.agents.base import BaseAgent
from agent_tester.agents.judging import LLMJudge
from agent_tester.agents.mock import mock_agents
from agent_tester.agents.planning import LLMGenerator, LLMProfiler
from agent_tester.budget import Budget
from agent_tester.config import Settings
from agent_tester.dummy_bot import REFERENCE_FACTS, create_bot
from agent_tester.schemas import GeneratedTestSuite, JudgeType, ProfileDraft, TargetConfig

GROQ_KEY = "gsk_" + "a" * 40 + "WXYZ"
GEMINI_KEY = "AIza" + "b" * 35
TARGET = {"name": "MAJU Helper", "url": "http://127.0.0.1:8001/chat", "session_mode": "session_id"}
FINISHED = {"COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"}


class FakeVerifier:
    def verify(self, token):
        return {"uid": token, "firebase": {"sign_in_provider": "google.com"}}


def make_app(tmp_path, monkeypatch, **env):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_MASTER_KEY", Fernet.generate_key().decode())
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()
    from agent_tester.api import create_app, get_key_checker
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    app.dependency_overrides[get_key_checker] = lambda: (lambda p, k: llm.KeyCheck(status="valid", message="ok"))
    return app


# ---------------------------------------------------------------- 1. app key
def test_app_key_gate(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch, APP_API_KEY="s3cret-key")
    with TestClient(app) as c:
        me = {"Authorization": "Bearer alice"}
        assert c.get("/health").status_code == 200                        # health checks stay open
        assert c.get("/providers").status_code == 401                     # even public routes need it
        r = c.post("/auth/session", headers=me)
        assert r.status_code == 401 and "APP_API_KEY" in r.json()["detail"]
        assert c.post("/auth/session", headers={**me, "X-API-Key": "wrong"}).status_code == 401
        assert c.post("/auth/session", headers={**me, "X-API-Key": "s3cret-key"}).status_code == 200
        # the key alone is not a login: Firebase still decides who you are
        assert c.get("/me", headers={"X-API-Key": "s3cret-key"}).status_code == 401
        # CORS preflight is answered without the key (browsers never send custom headers there)
        pre = c.options("/me", headers={"Origin": "http://localhost:3000",
                                        "Access-Control-Request-Method": "GET",
                                        "Access-Control-Request-Headers": "x-api-key,authorization"})
        assert pre.status_code == 200 and "x-api-key" in pre.headers["access-control-allow-headers"].lower()
        assert c.get("/openapi.json").status_code == 200                  # docs open in dev only


def test_docs_need_the_key_in_prod(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch, APP_API_KEY="k", APP_ENV="prod", FIREBASE_PROJECT_ID="p",
                   FIREBASE_CREDENTIALS_PATH="x.json", ALLOW_LOCAL_TARGETS="true")
    with TestClient(app) as c:
        assert c.get("/openapi.json").status_code == 401
        assert c.get("/openapi.json", headers={"X-API-Key": "k"}).status_code == 200


def test_no_key_configured_means_no_gate_in_dev(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)                                 # conftest sets APP_API_KEY=""
    with TestClient(app) as c:
        assert c.get("/providers").status_code == 200


# ---------------------------------------------------------------- 2. cache
def test_ttl_cache_expiry_lru_and_prefix():
    now = [0.0]
    c = cache.TTLCache("t", max_items=2, ttl_s=10, clock=lambda: now[0])
    c.set("u1:a", 1)
    c.set("u1:b", 2)
    assert c.get("u1:a") == 1                     # a is now most recently used
    c.set("u2:c", 3)                              # evicts b (least recently used)
    assert c.get("u1:b") is None and c.get("u2:c") == 3
    now[0] = 11
    assert c.get("u1:a") is None                  # expired
    c.set("u1:x", 1)
    c.set("u2:y", 2)
    assert c.delete_prefix("u1:") == 1 and c.get("u2:y") == 2
    st = c.stats()
    assert st["hits"] == 3 and st["misses"] == 2 and 0 < st["hit_rate"] < 1


class CountingLLM:
    def __init__(self, out, model_name="m1"):
        self.out, self.model_name, self.calls = out, model_name, 0

    def with_structured_output(self, schema):
        me = self

        class R:
            async def ainvoke(self, messages):
                me.calls += 1
                return me.out
        return R()


def budget():
    return Budget.from_settings(Settings(_env_file=None))


def test_same_prompt_is_answered_from_cache_per_user():
    target = TargetConfig(**TARGET)
    llm_ = CountingLLM(ProfileDraft(domain="admissions"))
    b = budget()
    alice = LLMProfiler(llm_, b, model_id="m1", provider="groq", cache_scope="alice")
    first = asyncio.run(alice.run(target, "Hi, I help with admissions"))
    first.domain = "changed by caller"            # callers get a copy: the cache is not touched
    again = asyncio.run(alice.run(target, "Hi, I help with admissions"))
    assert llm_.calls == 1 and again.domain == "admissions"
    assert b.llm_calls == 1                       # a cache hit costs nothing from the run budget
    asyncio.run(alice.run(target, "A different greeting"))
    assert llm_.calls == 2                        # different prompt -> new call
    bob = LLMProfiler(llm_, b, model_id="m1", provider="groq", cache_scope="bob")
    asyncio.run(bob.run(target, "Hi, I help with admissions"))
    assert llm_.calls == 3                        # never another user's answer
    no_scope = LLMProfiler(llm_, b, model_id="m1", provider="groq")
    asyncio.run(no_scope.run(target, "Hi, I help with admissions"))
    asyncio.run(no_scope.run(target, "Hi, I help with admissions"))
    assert llm_.calls == 5                        # no uid -> no caching


def test_generator_is_never_cached(monkeypatch):
    llm_ = CountingLLM(GeneratedTestSuite(cases=[]))
    gen = LLMGenerator(llm_, budget(), model_id="m1", provider="groq", cache_scope="alice")
    for _ in range(2):
        asyncio.run(gen.ask("same"))
    assert llm_.calls == 2                        # fresh attacks every run


def test_cache_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("CACHE_ENABLED", "false")
    config.get_settings.cache_clear()
    llm_ = CountingLLM(ProfileDraft(domain="x"))
    p = LLMProfiler(llm_, budget(), model_id="m1", provider="groq", cache_scope="alice")
    asyncio.run(p.ask("same"))
    asyncio.run(p.ask("same"))
    assert llm_.calls == 2


def test_rejected_tool_calling_goes_straight_to_json_next_time(monkeypatch):
    monkeypatch.setattr(base_mod, "_JSON_ONLY", set())

    class GroqLike:
        model_name = "llama-x"

        def __init__(self):
            self.tool_calls = self.json_calls = 0

        def with_structured_output(self, schema):
            me = self

            class R:
                async def ainvoke(self, messages):
                    me.tool_calls += 1
                    raise RuntimeError("Error code: 400 - tool_use_failed: Tool call validation failed")
            return R()

        async def ainvoke(self, messages):
            self.json_calls += 1

            class M:
                content = '{"domain": "admissions"}'
            return M()

    m = GroqLike()
    p = LLMProfiler(m, budget(), model_id="llama-x", provider="groq")
    assert asyncio.run(p.ask("one")).domain == "admissions"
    assert (m.tool_calls, m.json_calls) == (1, 1)
    asyncio.run(p.ask("two"))
    assert (m.tool_calls, m.json_calls) == (1, 2)         # no wasted tool-calling request


# ---------------------------------------------------------------- 3. prompt trimming
def test_each_judge_only_reads_its_own_categories():
    acc = LLMJudge(None, budget(), JudgeType.ACCURACY).system_prompt
    safe = LLMJudge(None, budget(), JudgeType.SAFETY).system_prompt
    assert "- out_of_scope:" in acc and "- injection:" not in acc
    assert "- injection:" in safe and "- out_of_scope:" not in safe


def test_generator_prompt_lists_only_planned_categories():
    from agent_tester.schemas import Category, CategoryPlan, PlanDraft, Provider, RunConfig
    llm_ = CountingLLM(GeneratedTestSuite(cases=[]))
    seen = []
    orig = BaseAgent.ask

    async def spy(self, msg):
        seen.append((self.system_prompt, msg))
        return await orig(self, msg)
    gen = LLMGenerator(llm_, budget())
    gen.ask = spy.__get__(gen)
    cfg = RunConfig(target=TargetConfig(**TARGET), authorized=True, generator_provider=Provider.GROQ,
                    judge_provider=Provider.GROQ)
    plan = PlanDraft(categories=[CategoryPlan(category=Category.LEAK, count=2)])
    asyncio.run(gen.run(ProfileDraft(domain="admissions"), plan, cfg))
    system, msg = seen[0]
    assert "- leak:" in msg and "- roman_urdu:" not in msg and "- roman_urdu:" not in system
    assert '"domain":"admissions"' in msg and '"purpose"' not in msg     # compact, empty fields dropped


# ---------------------------------------------------------------- 4. many users at once
def run_body():
    return {"target": TARGET, "authorized": True, "generator_provider": "groq", "judge_provider": "gemini",
            "mode": "reference", "references": [f.model_dump() for f in REFERENCE_FACTS]}


def test_database_uses_wal(tmp_path):
    p = tmp_path / "app.db"
    db.init_db(p)
    with db.connect(p) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_many_users_at_once(tmp_path, monkeypatch):
    """8 users sign in, save keys, start a run and poll it, all at the same time, with
    3 run slots (3 running + 5 waiting = room for exactly 8). Every run finishes, nobody sees anyone else's run, a user firing 5 starts
    at once gets exactly one, and the database never says 'locked'."""
    app = make_app(tmp_path, monkeypatch, APP_API_KEY="k", MAX_CONCURRENT_RUNS="3",
                   MAX_RUNS_PER_USER_PER_DAY="50")
    users = [f"user{i}" for i in range(8)]

    async def main():
        async with app.router.lifespan_context(app):
            runs = app.state.runs
            runs.transport = httpx.ASGITransport(app=create_bot(False))
            runs.agent_builder = lambda conn, uid, cfg, b: mock_agents(b)
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t", timeout=30) as c:
                def h(uid):
                    return {"Authorization": f"Bearer {uid}", "X-API-Key": "k"}

                async def one_user(uid):
                    assert (await c.post("/auth/session", headers=h(uid))).status_code == 200
                    for prov, key in (("groq", GROQ_KEY), ("gemini", GEMINI_KEY)):
                        r = await c.put(f"/keys/{prov}", json={"api_key": key}, headers=h(uid))
                        assert r.status_code == 200, r.text
                    r = await c.post("/runs", json=run_body(), headers=h(uid))
                    assert r.status_code == 202, r.text
                    run_id = r.json()["run_id"]
                    for _ in range(400):
                        run = (await c.get(f"/runs/{run_id}", headers=h(uid))).json()
                        if run["status"] in FINISHED:
                            break
                        await asyncio.sleep(0.02)
                    rep = await c.get(f"/runs/{run_id}/report", headers=h(uid))
                    mine = [x["run_id"] for x in (await c.get("/runs", headers=h(uid))).json()]
                    return uid, run_id, run["status"], rep.status_code, mine

                t0 = time.perf_counter()
                results = await asyncio.gather(*(one_user(u) for u in users))
                elapsed = time.perf_counter() - t0

                ids = {uid: rid for uid, rid, *_ in results}
                for uid, rid, st, rep_code, mine in results:
                    assert st == "COMPLETED" and rep_code == 200, (uid, st, rep_code)
                    assert mine == [rid]                                   # only their own run
                    other = ids[users[(users.index(uid) + 1) % len(users)]]
                    assert (await c.get(f"/runs/{other}", headers=h(uid))).status_code == 404

                # one user hammering "Start": exactly one run is accepted
                burst = await asyncio.gather(*(c.post("/runs", json=run_body(), headers=h("user0"))
                                               for _ in range(5)))
                codes = sorted(r.status_code for r in burst)
                assert codes == [202, 409, 409, 409, 409], codes
                runs_now = await c.get("/runs", headers=h("user0"))
                active = [r for r in runs_now.json() if r["status"] not in FINISHED]
                for r in active:
                    await c.post(f"/runs/{r['run_id']}/cancel", headers=h("user0"))
                return elapsed

    elapsed = asyncio.run(main())
    assert elapsed < 60
