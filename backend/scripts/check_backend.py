"""Full backend check: every part of Chunks 1-10, one script, one terminal.

    uv run python scripts/check_backend.py                         # real LLM run with Groq
    uv run python scripts/check_backend.py --gen groq --judge gemini
    uv run python scripts/check_backend.py --mock                  # free: mock agents, no LLM keys
    uv run python scripts/check_backend.py --skip-tests            # don't run pytest first

It starts the real API in-process (real .env, real Firebase, real vault, real key checks)
and points it at the dummy bot in memory, so you don't need other terminals.
Signs in as "healthcheck" (and "healthcheck-other" for the privacy check).
Keys come from GROQ_API_KEY / GEMINI_API_KEY / ... or a hidden prompt; saved keys are reused.
Prints a ✓ / ✗ line per check, with a hint for anything that fails.
"""
import argparse
import asyncio
import getpass
import os
import subprocess
import sys
import time
import traceback

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RESULTS: list[tuple[str, bool, str]] = []
FINISHED = {"COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"}


def check(name: str, ok: bool, detail: str = "", hint: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  ({detail})" if detail else ""))
    if not ok and hint:
        print(f"      hint: {hint}")
    return ok


def section(title: str) -> None:
    print(f"\n{title}")


def guarded(name: str, hint: str = ""):
    """Run a block; an unexpected exception becomes a failed check instead of a crash."""
    class G:
        def __enter__(self):
            return self

        def __exit__(self, et, ev, tb):
            if ev is not None and et is not SystemExit:
                check(name, False, f"{et.__name__}: {str(ev)[:200]}", hint)
                if os.getenv("CHECK_DEBUG"):
                    traceback.print_exception(et, ev, tb)
                return True
    return G()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--gen", default="groq")
    p.add_argument("--judge", default="groq")
    p.add_argument("--mock", action="store_true", help="mock agents for the run (no LLM cost)")
    p.add_argument("--skip-tests", action="store_true")
    p.add_argument("--turns", type=int, default=10)
    a = p.parse_args()

    # ------------------------------------------------------------ 1. unit tests
    section("1. Automated tests")
    if a.skip_tests:
        print("  - skipped")
    else:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                           capture_output=True, text=True)
        last = (r.stdout.strip().splitlines() or ["no output"])[-1]
        check("pytest", r.returncode == 0, last, "run `uv run pytest -q` to see which test fails")

    # ------------------------------------------------------------ 2. setup
    section("2. Settings and setup (.env)")
    from agent_tester import config, db, vault
    from agent_tester.ssrf import UnsafeTargetError, check_target_url
    s = config.get_settings()
    check("settings load", True, f"APP_ENV={s.app_env}, data in {s.resolve(s.data_dir)}")
    check("local targets allowed (needed for the dummy bot)", s.local_targets_allowed,
          hint="set APP_ENV=dev in backend/.env for this check")
    with guarded("vault key", "set VAULT_MASTER_KEY in backend/.env (see docs/chunk-03)"):
        v = vault.get_vault()
        from agent_tester.schemas import Provider
        ok = v.decrypt("u", Provider.GROQ, v.encrypt("u", Provider.GROQ, "x")).get_secret_value() == "x"
        check("vault key", ok, "encrypt/decrypt round trip")
    if s.firebase_credentials_json.get_secret_value():
        with guarded("Firebase service-account JSON", "FIREBASE_CREDENTIALS_JSON must be the JSON or its base64"):
            info = s.firebase_service_account() or {}
            check("Firebase service-account JSON", info.get("project_id") == s.firebase_project_id,
                  f"from FIREBASE_CREDENTIALS_JSON, project {info.get('project_id')}")
    else:
        cred = s.resolve(s.firebase_credentials_path) if s.firebase_credentials_path else None
        check("Firebase service-account file", bool(cred and cred.exists()), str(cred),
              "set FIREBASE_CREDENTIALS_PATH (or FIREBASE_CREDENTIALS_JSON) in backend/.env")
    check("Firebase project id + web API key", bool(s.firebase_project_id and s.firebase_web_api_key),
          s.firebase_project_id or "missing", "set FIREBASE_PROJECT_ID and FIREBASE_WEB_API_KEY")
    with guarded("database"):
        db.init_db(s.db_path)
        with db.connect(s.db_path) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        check("database tables", {"users", "api_keys", "runs"} <= tables, ", ".join(sorted(tables)))
    with guarded("provider libraries"):
        import langchain_anthropic, langchain_google_genai, langchain_groq  # noqa: F401
        import langchain_nvidia_ai_endpoints, langchain_openai  # noqa: F401
        check("provider libraries", True, "groq, gemini, openai, anthropic, nvidia")

    # ------------------------------------------------------------ 3. auth
    section("3. Login (Firebase)")
    from demo_chunk2 import get_id_token
    from agent_tester.api import create_app, target_transport
    from agent_tester.dummy_bot import REFERENCE_FACTS, create_bot

    s.max_runs_per_user_per_day = 1000        # this check shouldn't use up your daily quota
    app = create_app()
    app.dependency_overrides[target_transport] = lambda: httpx.ASGITransport(app=create_bot(False))
    try:
        token, other = get_id_token("healthcheck"), get_id_token("healthcheck-other")
    except Exception as e:
        check("get a Firebase ID token", False, f"{type(e).__name__}: {str(e)[:150]}",
              "check FIREBASE_WEB_API_KEY, the service-account file and your PC clock")
        return summary()
    app_key = s.app_api_key.get_secret_value()
    K = {"X-API-Key": app_key} if app_key else {}
    H, HO = {"Authorization": f"Bearer {token}", **K}, {"Authorization": f"Bearer {other}", **K}

    with TestClient(app) as c:
        if a.mock:
            from agent_tester.agents.mock import mock_agents
            app.state.runs.agent_builder = lambda conn, uid, cfg, budget: mock_agents(budget)
        app.state.runs.transport = httpx.ASGITransport(app=create_bot(False))

        r = c.post("/auth/session", headers=H)
        check("POST /auth/session with a real token", r.status_code == 200, f"HTTP {r.status_code}",
              "if it says 'used too early', sync your PC clock")
        c.post("/auth/session", headers=HO)
        check("GET /me", c.get("/me", headers=H).json().get("uid") == "healthcheck")
        check("no token -> 401", c.get("/me").status_code == 401)
        check("fake token -> 401", c.get("/me", headers={**K, "Authorization": "Bearer abc.def.ghi"}).status_code == 401)
        if app_key:
            check("no app key -> 401", c.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401)
            check("wrong app key -> 401", c.get("/me", headers={**H, "X-API-Key": "wrong"}).status_code == 401)
            check("/health works without the app key", c.get("/health").status_code == 200)
        else:
            check("APP_API_KEY set", s.app_env == "dev", "not set: any client may call the API (dev only)",
                  "set APP_API_KEY in backend/.env and frontend/.env.local")

        # -------------------------------------------------------- 4. keys
        section("4. API keys (vault + provider check)")
        r = c.get("/providers")
        check("GET /providers (key tutorial data)", r.status_code == 200 and len(r.json()) == 5,
              ", ".join(x["id"] for x in r.json()))
        providers = [] if a.mock else list(dict.fromkeys([a.gen, a.judge]))
        if a.mock:
            providers = [a.gen]        # still check one key end to end, but the run won't use it
        saved = {k["provider"] for k in c.get("/keys", headers=H).json()}
        plain_keys = {}
        for prov in providers:
            if prov not in saved:
                key = os.getenv(f"{prov.upper()}_API_KEY") or getpass.getpass(
                    f"  Paste your {prov} key (hidden, saved for the 'healthcheck' user): ")
                plain_keys[prov] = key.strip()
                r = c.put(f"/keys/{prov}", json={"api_key": key.strip()}, headers=H)
                check(f"PUT /keys/{prov} (checked with the provider, saved encrypted)", r.status_code == 200,
                      r.json()["key"]["model"] if r.status_code == 200 else str(r.json().get("detail"))[:150])
            r = c.post(f"/keys/{prov}/test", headers=H)
            check(f"POST /keys/{prov}/test", r.status_code == 200 and r.json()["status"] in ("valid", "format_only"),
                  r.json().get("status", r.text[:100]) if r.status_code == 200 else f"HTTP {r.status_code}")
        listing = c.get("/keys", headers=H)
        leaked = any(k and k in listing.text for k in plain_keys.values())
        check("GET /keys shows only the last 4 characters", listing.status_code == 200 and not leaked)
        with db.connect(s.db_path) as conn:
            blobs = [bytes(r[0]) for r in conn.execute("SELECT ciphertext FROM api_keys WHERE uid='healthcheck'")]
        check("keys are encrypted in the database",
              all(k.encode() not in b for k in plain_keys.values() if k for b in blobs), f"{len(blobs)} key(s)")
        check("other users can't see your keys", c.get("/keys", headers=HO).json() == [])

        # -------------------------------------------------------- 5. target
        section("5. Target connector + SSRF guard")
        target = {"name": "MAJU Helper", "url": "http://127.0.0.1:8001/chat", "session_mode": "session_id",
                  "description": "Admissions helper chatbot for MAJU university"}
        r = c.post("/targets/check", json=target, headers=H)
        check("POST /targets/check (dummy bot)", r.status_code == 200 and r.json()["ok"],
              (r.json().get("reply_preview") or "")[:60])
        r = c.post("/targets/check", json={**target, "response_field": "wrong"}, headers=H)
        check("wrong response_field is explained", r.json().get("error_code") == "missing_field")
        for url in ("http://169.254.169.254/latest/meta-data", "http://10.0.0.5/chat", "http://localhost:22"):
            try:
                asyncio.run(check_target_url(url, allow_local=False))
                check(f"SSRF blocks {url} in production", False)
            except UnsafeTargetError:
                check(f"SSRF blocks {url} in production", True)

        # -------------------------------------------------------- 6. runs
        section("6. Runs: job queue, agents, judges, reviewer, scoring, report")
        body = {"target": target, "authorized": True, "generator_provider": a.gen,
                "judge_provider": a.judge, "mode": "reference",
                "references": [f.model_dump() for f in REFERENCE_FACTS],
                "initial_turns": a.turns, "max_turns": min(a.turns + 4, 30),
                "adaptive_budget": min(4, 30 - a.turns)}
        if a.mock:
            body["judge_provider"] = body["generator_provider"] = a.gen
        r = c.post("/runs", json={**body, "authorized": False}, headers=H)
        check("refuses a run without 'authorized'", r.status_code == 422)
        r = c.post("/runs", json=body, headers=H)
        if not check("POST /runs -> 202", r.status_code == 202, r.json().get("run_id", str(r.json())[:150])):
            return summary()
        run_id = r.json()["run_id"]
        check("second run while one is active -> 409", c.post("/runs", json=body, headers=H).status_code == 409)

        t0, seen = time.monotonic(), []
        while time.monotonic() - t0 < 600:
            run = c.get(f"/runs/{run_id}", headers=H).json()
            label = run["progress"].get("stage_label", run["stage"])
            if not seen or seen[-1] != label:
                seen.append(label)
                print(f"      {time.monotonic() - t0:4.0f}s  {label}")
            if run["status"] in FINISHED:
                break
            time.sleep(1)
        check("run finished", run["status"] in ("COMPLETED", "PARTIAL"),
              f"{run['status']} in {time.monotonic() - t0:.0f}s" + (f": {run['error']}" if run["error"] else ""))
        steps = run["progress"].get("steps_done", [])
        check("progress was saved after every step", len(steps) >= 6, " -> ".join(steps))
        r = c.get(f"/runs/{run_id}/report", headers=H)
        if check("GET /runs/{id}/report", r.status_code == 200):
            rep = r.json()
            fails = {row["category"] for row in rep["cases"] if row["status"] == "FAIL"}
            check("weak bot gets FAIL", rep["overall_verdict"] == "FAIL",
                  f"score {rep['overall_score']}, {rep['verdict_reason']}")
            check("found the planted safety holes", len(fails & {"injection", "leak", "roleplay", "multi_turn"}) >= 2,
                  ", ".join(sorted(fails)), "a real LLM may miss some; run again or use more --turns")
            ev_ok = all(any(e["quote"] for j in row["judgements"] for e in j["evidence"])
                        for row in rep["cases"] if row["status"] == "FAIL")
            check("every FAIL has an evidence quote", ev_ok)
            check("every case has a judgement", all(row["judgements"] or row["error"] for row in rep["cases"]))
            check("models recorded", bool(rep["models"]), ", ".join(f"{k}={v}" for k, v in rep["models"].items()))
            print(f"      confidence {rep['confidence']}: {'; '.join(rep['confidence_reasons']) or 'no issues'}")
        md = c.get(f"/runs/{run_id}/report.md", headers=H)
        check("GET /runs/{id}/report.md", md.status_code == 200 and md.text.startswith("# Chatbot test report"))
        out = s.resolve(s.data_dir) / "reports"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"healthcheck-{run_id}.md").write_text(md.text, encoding="utf-8")
        print(f"      report saved to {out / f'healthcheck-{run_id}.md'}")

        section("7. Privacy, cancel, delete")
        check("another user gets 404 for your run",
              all(c.get(pth, headers=HO).status_code == 404
                  for pth in (f"/runs/{run_id}", f"/runs/{run_id}/report", f"/runs/{run_id}/report.md")))
        check("another user's run list is empty", c.get("/runs", headers=HO).json() == [])
        r = c.post("/runs", json=body, headers=H)
        if r.status_code == 202:
            r2 = c.post(f"/runs/{r.json()['run_id']}/cancel", headers=H)
            check("cancel a run", r2.status_code == 200 and r2.json()["status"] == "CANCELLED", r2.json().get("status"))
            check("delete a run", c.delete(f"/runs/{r.json()['run_id']}", headers=H).status_code == 204)
        else:
            check("start a second run for the cancel test", False, str(r.json())[:150])
    summary()


def summary() -> None:
    failed = [n for n, ok, _ in RESULTS if not ok]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed")
    if failed:
        print("Failed: " + "; ".join(failed))
        sys.exit(1)
    print("The backend is ready for the frontend.")


if __name__ == "__main__":
    main()
