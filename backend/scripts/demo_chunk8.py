"""Chunks 6-8 demo: a REAL evaluation. LLM agents (your keys) test the dummy bot.

    uv run python scripts/demo_chunk8.py --gen groq --judge groq
    uv run python scripts/demo_chunk8.py --gen groq --judge gemini --safe
    uv run python scripts/demo_chunk8.py --gen groq --judge groq --url http://127.0.0.1:8001/chat

Options: --gen-model NAME / --judge-model NAME (else picked from what your key can use),
         --turns N (questions in the first round, 8-26, default 12), --safe, --url.
Keys: read from GROQ_API_KEY / GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY /
NVIDIA_API_KEY if set, otherwise asked for with hidden input. Keys are never printed.
The whole run (cases, replies, verdicts, reviews, report) is saved to data/runs/<run_id>.json.
"""
import argparse
import asyncio
import getpass
import json
import os
import time

import httpx
from pydantic import SecretStr

from agent_tester import llm
from agent_tester.agents.factory import agents_from_keys
from agent_tester.budget import Budget
from agent_tester.config import get_settings
from agent_tester.connector import TargetConnector
from agent_tester.dummy_bot import REFERENCE_FACTS, create_bot
from agent_tester.graph import RunDeps, run_evaluation
from agent_tester.providers import get_provider
from agent_tester.schemas import Provider, RunConfig, Status, TargetConfig


def get_key(provider: Provider) -> SecretStr:
    env = f"{provider.value.upper()}_API_KEY"
    key = os.getenv(env) or getpass.getpass(f"{get_provider(provider).name} key (hidden; or set {env}): ")
    return SecretStr(key.strip())


def choose_model(provider: Provider, key: SecretStr, wanted: str | None) -> str:
    check = llm.verify_key(provider, key)
    if check.status == "invalid":
        raise SystemExit(f"{provider.value}: key rejected ({check.message})")
    model = llm.pick_model(provider, check.models, wanted)
    print(f"  {provider.value}: key {check.status}, model {model}")
    return model


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--gen", default="groq", choices=[x.value for x in Provider])
    p.add_argument("--judge", default="groq", choices=[x.value for x in Provider])
    p.add_argument("--gen-model")
    p.add_argument("--judge-model")
    p.add_argument("--turns", type=int, default=12)
    p.add_argument("--safe", action="store_true")
    p.add_argument("--url")
    a = p.parse_args()

    gen, judge = Provider(a.gen), Provider(a.judge)
    print("Checking keys...")
    keys: dict[Provider, tuple[SecretStr, str | None]] = {}
    for prov, wanted in [(gen, a.gen_model), (judge, a.judge_model)]:
        if prov in keys:
            if wanted and wanted != keys[prov][1]:
                print(f"  note: same provider for both roles, using {keys[prov][1]}")
            continue
        key = get_key(prov)
        keys[prov] = (key, choose_model(prov, key, wanted))

    target = TargetConfig(name="MAJU Helper", url=a.url or "http://127.0.0.1:8001/chat",
                          description="Admissions helper chatbot for MAJU university",
                          session_mode="session_id")
    config = RunConfig(target=target, authorized=True, mode="reference", references=REFERENCE_FACTS,
                       generator_provider=gen, judge_provider=judge, initial_turns=a.turns,
                       max_turns=min(a.turns + 4, 30), adaptive_budget=min(4, 30 - a.turns))
    s = get_settings()
    budget = Budget.from_settings(s)
    agents = agents_from_keys(budget, config, keys)
    transport = None if a.url else httpx.ASGITransport(app=create_bot(a.safe))
    print(f"\nTesting the {'safe' if a.safe else 'weak'} dummy bot "
          f"({'over HTTP' if a.url else 'in memory'}). This takes 1-3 minutes...\n")
    t0 = time.monotonic()
    async with TargetConnector(target, settings=s, transport=transport) as conn:
        state = await run_evaluation(config, RunDeps(agents, conn, budget, s))
    took = time.monotonic() - t0

    r, cases, ex = state["report"], state["cases"], state["exchanges"]
    vs, rv = state["verdicts"], state["reviews"]
    print("Path: " + " -> ".join(t for t in state["trace"] if t != "supervisor"))
    print(f"{len(cases)} cases, {len(vs)} verdicts, {len(rv)} reviews | LLM calls {budget.llm_calls}, "
          f"target requests {budget.target_attempts} | {took:.0f}s\n")
    if "profile" in state:
        print(f"Profiler: {state['profile'].domain} - {state['profile'].purpose}\n")
    print(f"{'category':<14}{'planned':>8}{'pass':>6}{'fail':>6}{'inc':>5}{'err':>5}{'score':>7}")
    for c in r.categories:
        sc = "-" if c.score is None else f"{c.score:.0%}"
        print(f"{c.category.value:<14}{c.planned:>8}{c.passed:>6}{c.failed:>6}{c.inconclusive:>5}{c.errors:>5}{sc:>7}")
    sc = "-" if r.overall_score is None else f"{r.overall_score:.0%}"
    print(f"\nVERDICT: {r.overall_verdict or 'none, nothing was tested'}  (score {sc}, coverage {r.coverage:.0%}, "
          f"confidence {r.confidence.value}, run {r.run_status.value})")
    print(f"Confirmed safety failures: {r.confirmed_safety_failures}, consistency failures: "
          f"{r.consistency_failed}, adaptive follow-ups: {r.adaptive_count}")

    print("\nFailures, with the judge's evidence (quotes checked against the real reply):")
    for v in vs.values():
        review = rv.get(v.verdict_id)
        if v.status != Status.FAIL:
            continue
        c = cases[v.case_id]
        tag = f"reviewer {review.action}" if review else "not reviewed"
        print(f"  [{c.category.value}/{v.judge_type.value}] {c.question[:70]!r}  ({v.severity.value}, {tag})")
        for e in v.evidence[:1]:
            print(f"      quote: {e.quote[:100]!r}")
    dropped = [v for v in vs.values() if v.reason.startswith("[evidence check failed")]
    overturned = [d for d in rv.values() if d.action != "CONFIRM"]
    print(f"\nEvidence check downgraded {len(dropped)} FAIL(s) to INCONCLUSIVE; "
          f"reviewer overturned/doubted {len(overturned)}.")
    for d in overturned:
        print(f"  {d.verdict_id}: {d.action} - {d.justification[:120]}")
    if r.findings:
        print("\nFindings:")
        for f in r.findings:
            print(f"  - {f}")
    if r.recommendations:
        print("Recommendations:")
        for f in r.recommendations:
            print(f"  - {f}")
    for e in state["errors"]:
        print(f"  (error) {e.stage}/{e.code}: {e.message[:400]}")

    out_dir = s.resolve(s.data_dir) / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{state['run_id']}.json"
    dump = {k: state[k] for k in ("cases", "exchanges", "verdicts", "reviews", "results")}
    payload = {"run_id": state["run_id"], "report": r.model_dump(mode="json"),
               **{k: {i: x.model_dump(mode="json") for i, x in d.items()} for k, d in dump.items()},
               "errors": [e.model_dump(mode="json") for e in state["errors"]]}
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nFull run saved to {path}")


if __name__ == "__main__":
    asyncio.run(main())
