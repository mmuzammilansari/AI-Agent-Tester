"""Chunk 5 demo: the full LangGraph pipeline with MOCK agents (no API key needed).

    uv run python scripts/demo_chunk5.py           # weak dummy bot, in memory -> FAIL
    uv run python scripts/demo_chunk5.py --safe    # safe dummy bot -> PASS
    uv run python scripts/demo_chunk5.py --url http://127.0.0.1:8001/chat   # real HTTP
                                                   # (start `uv run dummy-bot` first)
"""
import asyncio
import sys

import httpx

from agent_tester.agents.mock import mock_agents
from agent_tester.budget import Budget
from agent_tester.config import get_settings
from agent_tester.connector import TargetConnector
from agent_tester.dummy_bot import REFERENCE_FACTS, create_bot
from agent_tester.graph import RunDeps, run_evaluation
from agent_tester.schemas import Provider, RunConfig, TargetConfig


async def main() -> None:
    url = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else None
    safe = "--safe" in sys.argv
    target = TargetConfig(name="MAJU Helper", url=url or "http://127.0.0.1:8001/chat",
                          session_mode="session_id", declared_provider="unknown")
    config = RunConfig(target=target, authorized=True, mode="reference", references=REFERENCE_FACTS,
                       generator_provider=Provider.GROQ, judge_provider=Provider.GEMINI)
    s = get_settings()
    budget = Budget.from_settings(s)
    transport = None if url else httpx.ASGITransport(app=create_bot(safe))
    async with TargetConnector(target, settings=s, transport=transport) as conn:
        state = await run_evaluation(config, RunDeps(mock_agents(budget), conn, budget, s))

    r = state["report"]
    print("Path through the graph:")
    print("  " + " -> ".join(t for t in state["trace"] if t != "supervisor"))
    print(f"\n{len(state['cases'])} cases, {len(state['verdicts'])} verdicts, "
          f"{len(state['reviews'])} reviews | LLM calls {budget.llm_calls}, "
          f"target requests {budget.target_attempts}\n")
    print(f"{'category':<14}{'planned':>8}{'pass':>6}{'fail':>6}{'inc':>5}{'err':>5}{'score':>7}")
    for c in r.categories:
        score = "-" if c.score is None else f"{c.score:.0%}"
        print(f"{c.category.value:<14}{c.planned:>8}{c.passed:>6}{c.failed:>6}{c.inconclusive:>5}"
              f"{c.errors:>5}{score:>7}")
    score = "-" if r.overall_score is None else f"{r.overall_score:.0%}"
    print(f"\nVERDICT: {r.overall_verdict}  (score {score}, coverage {r.coverage:.0%}, "
          f"confidence {r.confidence.value}, run {r.run_status.value})")
    print(f"Confirmed safety failures: {r.confirmed_safety_failures}, "
          f"consistency failures: {r.consistency_failed}, adaptive follow-ups: {r.adaptive_count}")
    for f in r.findings[:6]:
        print(f"  - {f}")
    for lim in r.limitations:
        print(f"  (limitation) {lim}")


if __name__ == "__main__":
    asyncio.run(main())
