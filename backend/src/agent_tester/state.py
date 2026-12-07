"""Shared LangGraph state for one test run.

Everything the agents produce is kept in dicts keyed by a trusted ID
(case_id, exchange case_id, verdict_id, review verdict_id). Reducers decide how
two writes to the same key combine:

* first_write_wins: the first value for an ID is kept, later duplicates are ignored.
  This fixes the spec's "merge_ids" crash: a retried node or a parallel branch that
  writes the same ID again no longer raises, and nothing gets overwritten silently.
* lists of errors are appended.
"""
import operator
from typing import Annotated, Any, TypedDict

from agent_tester.schemas import (
    CaseResult, EvaluationReport, Exchange, PlanDraft, ProfileDraft, ReviewDecision,
    RunConfig, RunError, RunStatus, TestCase, Verdict,
)


def first_write_wins(old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(old or {})
    for key, value in (new or {}).items():
        merged.setdefault(key, value)
    return merged


class RunState(TypedDict, total=False):
    # ---- input (set once at start)
    run_id: str
    config: RunConfig

    # ---- produced by workers
    preflight: Exchange
    profile: ProfileDraft
    plan: PlanDraft
    cases: Annotated[dict[str, TestCase], first_write_wins]          # key: case_id
    exchanges: Annotated[dict[str, Exchange], first_write_wins]      # key: case_id
    verdicts: Annotated[dict[str, Verdict], first_write_wins]        # key: verdict_id
    reviews: Annotated[dict[str, ReviewDecision], first_write_wins]  # key: verdict_id
    adaptive_round: int
    results: dict[str, CaseResult]                                   # key: case_id (finalizer)
    report: EvaluationReport

    # ---- control
    status: RunStatus
    steps: int
    stop_reason: str            # why the run stopped early (budget, deadline, step limit)
    trace: Annotated[list[str], operator.add]     # node order, for the demo and debugging
    errors: Annotated[list[RunError], operator.add]
