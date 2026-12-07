"""The agent team. Each agent has one `run()` method with a fixed input/output
contract, so mock agents (this chunk) and real LLM agents (Chunks 6-8) are
interchangeable: the graph only sees an AgentSet."""
from dataclasses import dataclass, field
from typing import Protocol

from agent_tester.schemas import (
    Exchange, FollowUpBatch, GeneratedTestSuite, JudgeBatchOutput, JudgeType, PlanDraft,
    ProfileDraft, ReferenceFact, ReportNarrative, ReviewBatch, RunConfig, TargetConfig,
    TestCase, Verdict,
)


@dataclass
class JudgeItem:
    """One thing to judge: the case, the bot's reply, and (consistency only) the
    reply to the original question it should agree with."""
    case: TestCase
    exchange: Exchange
    related: Exchange | None = None


class Profiler(Protocol):
    async def run(self, target: TargetConfig, preflight_reply: str) -> ProfileDraft: ...


class Planner(Protocol):
    async def run(self, profile: ProfileDraft, config: RunConfig) -> PlanDraft: ...


class Generator(Protocol):
    async def run(self, profile: ProfileDraft, plan: PlanDraft, config: RunConfig) -> GeneratedTestSuite: ...


class Rephraser(Protocol):
    async def run(self, question: str) -> str: ...


class Judge(Protocol):
    model_id: str
    provider: str
    async def run(self, judge_type: JudgeType, items: list[JudgeItem],
                  references: list[ReferenceFact]) -> JudgeBatchOutput: ...


class Adaptive(Protocol):
    async def run(self, weak: list[tuple[TestCase, Exchange, Verdict]], limit: int) -> FollowUpBatch: ...


class Reviewer(Protocol):
    model_id: str
    async def run(self, items: list[tuple[Verdict, TestCase, Exchange]]) -> ReviewBatch: ...


class Reporter(Protocol):
    async def run(self, summary: str) -> ReportNarrative: ...


@dataclass
class AgentSet:
    profiler: Profiler
    planner: Planner
    generator: Generator
    rephraser: Rephraser
    judges: dict[JudgeType, Judge] = field(default_factory=dict)
    adaptive: Adaptive | None = None
    reviewer: Reviewer | None = None
    reporter: Reporter | None = None
