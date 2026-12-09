"""Builds the real agent team for one run.

The user picks two providers in the run form:
* generator_provider -> profiler, planner, generator, rephraser, adaptive attacker, reporter
* judge_provider     -> the three judges and the reviewer
Using a different provider for judging than for generating (config.independent) means
the model that wrote a trick question is not the one deciding if the bot fell for it.
"""
import sqlite3
from collections.abc import Callable

from pydantic import SecretStr

from agent_tester.agents import AgentSet
from agent_tester.agents.judging import LLMJudge
from agent_tester.agents.planning import LLMGenerator, LLMPlanner, LLMProfiler, LLMRephraser
from agent_tester.agents.review import LLMAdaptive, LLMReporter, LLMReviewer
from agent_tester.budget import Budget
from agent_tester.llm import make_chat_model
from agent_tester.schemas import JudgeType, Provider, RunConfig

MAX_TOKENS = 8192          # a 20-question suite or an 8-item judge batch needs room

# (provider, role) -> LangChain chat model
ModelMaker = Callable[[Provider, str], object]


def model_name(llm) -> str:
    return str(getattr(llm, "model_name", None) or getattr(llm, "model", None) or "unknown")


def build_agents(budget: Budget, gen_provider: Provider, judge_provider: Provider,
                 make: ModelMaker, cache_scope: str | None = None) -> AgentSet:
    """cache_scope: the user's uid. Cacheable agents reuse answers only within it."""
    def agent(cls, provider: Provider, role: str, **kw):
        llm = make(provider, role)
        return cls(llm, budget, model_id=model_name(llm), provider=provider.value,
                   cache_scope=cache_scope, **kw)

    g, j = gen_provider, judge_provider
    return AgentSet(
        profiler=agent(LLMProfiler, g, "profiler"),
        planner=agent(LLMPlanner, g, "planner"),
        generator=agent(LLMGenerator, g, "generator"),
        rephraser=agent(LLMRephraser, g, "generator"),
        judges={jt: agent(LLMJudge, j, "judge", judge_type=jt) for jt in JudgeType},
        adaptive=agent(LLMAdaptive, g, "attacker"),
        reviewer=agent(LLMReviewer, j, "reviewer"),
        reporter=agent(LLMReporter, g, "reporter"),
    )


def agents_from_keys(budget: Budget, config: RunConfig,
                     keys: dict[Provider, tuple[SecretStr, str | None]]) -> AgentSet:
    """keys: provider -> (api_key, model or None). Used by the demo script and tests."""
    def make(provider: Provider, role: str):
        key, model = keys[provider]
        return make_chat_model(provider, key, model, role, MAX_TOKENS)  # type: ignore[arg-type]
    return build_agents(budget, config.generator_provider, config.judge_provider, make)


def agents_for_user(conn: sqlite3.Connection, vault, uid: str, config: RunConfig,
                    budget: Budget) -> AgentSet:
    """Used by the run worker (Chunk 10): models come from the user's saved, encrypted keys."""
    from agent_tester.llm import chat_model_for_user

    def make(provider: Provider, role: str):
        return chat_model_for_user(conn, vault, uid, provider, role, MAX_TOKENS)  # type: ignore[arg-type]
    return build_agents(budget, config.generator_provider, config.judge_provider, make, cache_scope=uid)
