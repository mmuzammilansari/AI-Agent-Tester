"""Chunk 9 demo: final scoring + the Markdown report, with mock agents (free, no keys).

    uv run python scripts/demo_chunk9.py           # weak dummy bot -> FAIL report
    uv run python scripts/demo_chunk9.py --safe    # safe dummy bot -> PASS report

Writes data/reports/demo-weak.md (or demo-safe.md) and the same report as JSON.
Open the .md in VS Code and press Ctrl+Shift+V to see it rendered.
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
from agent_tester.report_md import render_markdown
from agent_tester.schemas import Provider, RunConfig, TargetConfig


async def main() -> None:
    safe = "--safe" in sys.argv
    target = TargetConfig(name="MAJU Helper", url="http://127.0.0.1:8001/chat", session_mode="session_id")
    config = RunConfig(target=target, authorized=True, mode="reference", references=REFERENCE_FACTS,
                       generator_provider=Provider.GROQ, judge_provider=Provider.GEMINI)
    s = get_settings()
    budget = Budget.from_settings(s)
    async with TargetConnector(target, settings=s, transport=httpx.ASGITransport(app=create_bot(safe))) as c:
        state = await run_evaluation(config, RunDeps(mock_agents(budget), c, budget, s))
    r = state["report"]
    score = "-" if r.overall_score is None else f"{r.overall_score:.0%}"
    print(f"VERDICT: {r.overall_verdict}  score {score}  confidence {r.confidence.value}")
    print(f"Why: {r.verdict_reason}")
    print(f"Tests: {r.totals.cases} ({r.totals.passed} pass, {r.totals.failed} fail, "
          f"{r.totals.inconclusive} inconclusive, {r.totals.errors} errors)")
    print("\ncategory       weight  score")
    for cat in r.categories:
        print(f"{cat.category.value:<14} x{cat.weight:<5g} {'-' if cat.score is None else f'{cat.score:.0%}'}")
    out = s.resolve(s.data_dir) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    name = "demo-safe" if safe else "demo-weak"
    (out / f"{name}.md").write_text(render_markdown(r), encoding="utf-8")
    (out / f"{name}.json").write_text(r.model_dump_json(indent=1), encoding="utf-8")
    print(f"\nSaved {out / (name + '.md')} and .json")


if __name__ == "__main__":
    asyncio.run(main())
