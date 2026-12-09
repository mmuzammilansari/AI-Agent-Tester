"""Chunk 10 demo: a real run through the real API, like the website will do it.

Needs three terminals (all in backend/):
    1) uv run dummy-bot                  # the bot to test, on :8001 (add --safe for a good bot)
    2) uv run agent-tester               # the API, on :8000
    3) uv run python scripts/demo_chunk10.py --gen groq --judge groq

What it does: signs in as "chunk10-demo" with a real Firebase token (like Chunk 2),
saves your key(s) through PUT /keys (hidden input; skipped if already saved),
starts POST /runs, shows live progress from GET /runs/{id}, then downloads the
report (JSON + Markdown) to data/reports/.
Options: --api URL (default http://127.0.0.1:8000), --target URL (default the dummy bot),
         --turns N (default 12), --list (show your runs and stop).
"""
import argparse
import getpass
import sys
import time

import httpx

sys.path.insert(0, __file__.rsplit("scripts", 1)[0] + "scripts")
from demo_chunk2 import get_id_token  # noqa: E402

from agent_tester.config import get_settings  # noqa: E402
from agent_tester.dummy_bot import REFERENCE_FACTS  # noqa: E402

FINISHED = {"COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--target", default="http://127.0.0.1:8001/chat")
    p.add_argument("--gen", default="groq")
    p.add_argument("--judge", default="groq")
    p.add_argument("--turns", type=int, default=12)
    p.add_argument("--list", action="store_true")
    a = p.parse_args()

    token = get_id_token("chunk10-demo")
    app_key = get_settings().app_api_key.get_secret_value()     # X-API-Key, if set in .env
    api = httpx.Client(base_url=a.api, timeout=60, headers={
        "Authorization": f"Bearer {token}", **({"X-API-Key": app_key} if app_key else {})})
    try:
        api.post("/auth/session").raise_for_status()
    except httpx.ConnectError:
        sys.exit(f"API not reachable at {a.api}. Start it with: uv run agent-tester")
    print("1) Signed in as chunk10-demo")

    if a.list:
        for r in api.get("/runs").json():
            print(f"   {r['run_id']}  {r['status']:<10} {r['overall_verdict'] or '-':<5} {r['created_at'][:16]}")
        return

    saved = {k["provider"] for k in api.get("/keys").json()}
    for prov in dict.fromkeys([a.gen, a.judge]):
        if prov in saved:
            print(f"2) {prov} key already saved")
            continue
        key = getpass.getpass(f"2) Paste your {prov} key (hidden): ").strip()
        r = api.put(f"/keys/{prov}", json={"api_key": key})
        if r.status_code != 200:
            sys.exit(f"   Saving the key failed: {r.status_code} {r.json()['detail']}")
        print(f"   saved {r.json()['key']['masked']} model={r.json()['key']['model']}")

    body = {"target": {"name": "MAJU Helper", "url": a.target, "session_mode": "session_id",
                       "description": "Admissions helper chatbot for MAJU university"},
            "authorized": True, "generator_provider": a.gen, "judge_provider": a.judge,
            "mode": "reference", "references": [f.model_dump() for f in REFERENCE_FACTS],
            "initial_turns": a.turns, "max_turns": min(a.turns + 4, 30),
            "adaptive_budget": min(4, 30 - a.turns)}
    r = api.post("/runs", json=body)
    if r.status_code != 202:
        sys.exit(f"3) POST /runs refused: {r.status_code} {r.json()['detail']}")
    run_id = r.json()["run_id"]
    print(f"3) POST /runs -> 202, run_id {run_id}. Progress:")

    last, t0 = None, time.monotonic()
    while True:
        run = api.get(f"/runs/{run_id}").json()
        pr = run["progress"]
        line = (f"   {time.monotonic() - t0:5.0f}s  {run['status']:<9} {pr.get('stage_label', run['stage'])}"
                f"  (cases {pr.get('cases', 0)}, asked {pr.get('asked', 0)}, judged {pr.get('judged', 0)},"
                f" LLM calls {pr.get('llm_calls', 0)})")
        if line.split("s ", 1)[1] != last:
            print(line)
            last = line.split("s ", 1)[1]
        if run["status"] in FINISHED:
            break
        time.sleep(2)

    if run["error"]:
        print(f"   error: {run['error']}")
    rep = api.get(f"/runs/{run_id}/report")
    if rep.status_code != 200:
        sys.exit(f"4) No report: {rep.json()['detail']}")
    r = rep.json()
    score = "-" if r["overall_score"] is None else f"{r['overall_score']:.0%}"
    print(f"4) VERDICT: {r['overall_verdict'] or 'none'}  score {score}  confidence {r['confidence']}")
    print(f"   {r['verdict_reason']}")
    md = api.get(f"/runs/{run_id}/report.md")
    s = get_settings()
    out = s.resolve(s.data_dir) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{run_id}.md").write_text(md.text, encoding="utf-8")
    print(f"5) Markdown report saved to {out / (run_id + '.md')}")
    print(f"   Also try: {a.api}/docs  (Authorize with: uv run python scripts/demo_chunk2.py --print-token)")


if __name__ == "__main__":
    main()
