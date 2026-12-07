"""Hard limits for one run (loop guards). One Budget object per run, shared by all
nodes, so parallel judges count against the same limits.

When a limit is hit, BudgetExceeded is raised inside the node; the node records
what it finished, and the supervisor sends the run to the finalizer (PARTIAL).
"""
import time
from dataclasses import dataclass, field

from agent_tester.config import Settings


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    max_llm_calls: int
    max_llm_attempts: int
    max_target_attempts: int
    deadline_at: float                       # time.monotonic() value
    finalize_reserve_s: float
    llm_calls: int = 0
    llm_attempts: int = 0
    target_attempts: int = 0
    _clock: object = field(default=time.monotonic, repr=False)

    @classmethod
    def from_settings(cls, s: Settings, clock=time.monotonic) -> "Budget":
        return cls(s.max_llm_calls, s.max_llm_attempts, s.max_target_attempts,
                   deadline_at=clock() + s.run_deadline_s,
                   finalize_reserve_s=s.finalize_reserve_s, _clock=clock)

    def seconds_left(self) -> float:
        return self.deadline_at - self._clock()

    def time_is_up(self) -> bool:
        """True once only the reserve for finalizing + reporting is left."""
        return self.seconds_left() <= self.finalize_reserve_s

    def take_llm_call(self) -> None:
        if self.llm_calls >= self.max_llm_calls:
            raise BudgetExceeded(f"LLM call limit ({self.max_llm_calls}) reached")
        if self.time_is_up():
            raise BudgetExceeded("Run deadline reached")
        self.llm_calls += 1

    def take_llm_attempt(self) -> None:
        if self.llm_attempts >= self.max_llm_attempts:
            raise BudgetExceeded(f"LLM attempt limit ({self.max_llm_attempts}) reached")
        self.llm_attempts += 1

    def take_target_attempts(self, n: int) -> None:
        self.target_attempts += n

    def target_exhausted(self) -> bool:
        return self.target_attempts >= self.max_target_attempts

    def exhausted(self) -> str | None:
        """Reason to stop, or None."""
        if self.time_is_up():
            return "deadline"
        if self.llm_calls >= self.max_llm_calls:
            return "llm_call_limit"
        if self.target_exhausted():
            return "target_attempt_limit"
        return None
