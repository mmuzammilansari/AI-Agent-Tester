"""Chunk 10: the background job queue that runs evaluations.

POST /runs answers at once with a run_id; the evaluation itself runs here as an
asyncio task inside the API process (no Redis/Celery needed for a student-scale app):

    POST /runs -> db row QUEUED -> RunManager.start() -> task waits for a free slot
               -> RUNNING (progress written to the db after every graph step)
               -> COMPLETED / PARTIAL / ABORTED / FAILED (report saved)  or CANCELLED

* A semaphore allows max_concurrent_runs at once; extra runs wait as QUEUED.
* Cancel = task.cancel(); the task records CANCELLED.
* If the server stops, runs still QUEUED/RUNNING are marked FAILED on the next start
  (db.mark_interrupted_runs), so nothing spins forever.
* The target's auth token and the LLM keys only live in memory for the run's duration.
"""
import asyncio
import json
import logging
from collections.abc import Callable
from pathlib import Path

from agent_tester import db
from agent_tester.agents import AgentSet
from agent_tester.budget import Budget
from agent_tester.config import Settings
from agent_tester.connector import TargetConnector
from agent_tester.graph import RunDeps, run_evaluation
from agent_tester.schemas import RunConfig, RunStatus
from agent_tester.state import RunState

log = logging.getLogger("agent_tester.jobs")

STAGE_LABELS = {
    "queued": "Waiting for a free slot", "starting": "Starting", "preflight": "Checking the bot is up",
    "profiler": "Learning what the bot does", "planner": "Planning the tests",
    "generator": "Writing test questions", "executor": "Asking the bot", "judges": "Judging the replies",
    "adaptive": "Writing follow-up attacks", "reviewer": "Double-checking failures",
    "finalizer": "Settling results", "reporter": "Writing the report", "done": "Finished",
}

# (conn, uid, config, budget) -> AgentSet
AgentBuilder = Callable[..., AgentSet]


def default_agent_builder(conn, uid: str, config: RunConfig, budget: Budget) -> AgentSet:
    from agent_tester.agents.factory import agents_for_user
    from agent_tester.vault import get_vault
    return agents_for_user(conn, get_vault(), uid, config, budget)


def progress_of(state: RunState, budget: Budget) -> tuple[str, dict]:
    """Small summary of the state for the progress page."""
    trace = [t for t in state.get("trace", []) if t != "supervisor"]
    stage = trace[-1] if trace else "starting"
    cases = state.get("cases", {})
    return stage, {
        "stage_label": STAGE_LABELS.get(stage, stage),
        "steps_done": trace,
        "cases": len(cases),
        "asked": len(state.get("exchanges", {})),
        "judged": len(state.get("verdicts", {})),
        "reviewed": len(state.get("reviews", {})),
        "adaptive_round": state.get("adaptive_round", 0),
        "llm_calls": budget.llm_calls,
        "target_requests": budget.target_attempts,
        "errors": len(state.get("errors", [])),
    }


def run_details(state: RunState) -> dict:
    """Everything a run produced, as JSON (kept in the db for debugging and the viva)."""
    out: dict = {k: {i: x.model_dump(mode="json") for i, x in state.get(k, {}).items()}
                 for k in ("cases", "exchanges", "verdicts", "reviews", "results")}
    if "profile" in state:
        out["profile"] = state["profile"].model_dump(mode="json")
    if "plan" in state:
        out["plan"] = state["plan"].model_dump(mode="json")
    out["errors"] = [e.model_dump(mode="json") for e in state.get("errors", [])]
    out["trace"] = [t for t in state.get("trace", []) if t != "supervisor"]
    out["stop_reason"] = state.get("stop_reason")
    return out


class RunManager:
    def __init__(self, settings: Settings, db_path: Path, transport=None,
                 agent_builder: AgentBuilder = default_agent_builder):
        self.settings = settings
        self.db_path = db_path
        self.transport = transport              # tests: send target requests to an in-memory bot
        self.agent_builder = agent_builder      # tests: fake LLM agents
        self.slots = asyncio.Semaphore(settings.max_concurrent_runs)
        self.tasks: dict[str, asyncio.Task] = {}
        self._stopping = False

    # ------------------------------------------------------------ control
    def start(self, uid: str, run_id: str, config: RunConfig) -> None:
        task = asyncio.create_task(self._run(uid, run_id, config), name=run_id)
        self.tasks[run_id] = task
        task.add_done_callback(lambda _t: self.tasks.pop(run_id, None))

    def cancel(self, run_id: str) -> bool:
        task = self.tasks.get(run_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def wait(self, run_id: str) -> None:
        task = self.tasks.get(run_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def shutdown(self) -> None:
        self._stopping = True
        tasks = list(self.tasks.values())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------ the job
    def _update(self, run_id: str, **kw) -> None:
        with db.connect(self.db_path) as conn:
            db.update_run(conn, run_id, **kw)

    async def _run(self, uid: str, run_id: str, config: RunConfig) -> None:
        try:
            async with self.slots:
                self._update(run_id, status=RunStatus.RUNNING.value, stage="starting", started=True,
                             progress={"stage_label": STAGE_LABELS["starting"]})
                budget = Budget.from_settings(self.settings)
                with db.connect(self.db_path) as conn:
                    agents = self.agent_builder(conn, uid, config, budget)

                last_stage = ""

                def on_step(state: RunState) -> None:
                    nonlocal last_stage
                    stage, progress = progress_of(state, budget)
                    if stage != last_stage:             # one small write per finished node
                        last_stage = stage
                        self._update(run_id, stage=stage, progress=progress)

                async with TargetConnector(config.target, settings=self.settings,
                                           transport=self.transport) as target:
                    state = await run_evaluation(config, RunDeps(agents, target, budget, self.settings),
                                                 run_id=run_id, on_step=on_step)
                report = state["report"]
                _, progress = progress_of(state, budget)
                with db.connect(self.db_path) as conn:
                    db.update_run(conn, run_id, progress={**progress, "stage_label": STAGE_LABELS["done"]})
                    db.save_run_result(conn, run_id, report.run_status.value, report.model_dump_json(),
                                       json.dumps(run_details(state), ensure_ascii=False),
                                       report.overall_verdict, report.overall_score)
        except asyncio.CancelledError:
            if self._stopping:
                self._update(run_id, status=RunStatus.FAILED.value, stage="done", finished=True,
                             error="The server stopped during this run")
            else:
                self._update(run_id, status=RunStatus.CANCELLED.value, stage="done", finished=True,
                             error="Cancelled by the user")
        except LookupError as e:                       # a key was deleted after the run was queued
            self._update(run_id, status=RunStatus.FAILED.value, stage="done", finished=True,
                         error=f"{e}. Save it on the Keys page and start again.")
        except Exception as e:                         # never let a run die silently
            log.exception("run %s failed", run_id)
            self._update(run_id, status=RunStatus.FAILED.value, stage="done", finished=True,
                         error=f"{type(e).__name__}: {str(e)[:300]}")
