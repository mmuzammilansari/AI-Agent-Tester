"""Data contracts (Pydantic models) shared by every layer.

Rules used throughout:
* DTO base forbids unknown fields (extra="forbid"): if an LLM invents a field, validation fails.
* IDs, timestamps, provider/model names are assigned by trusted Python code, never by an LLM.
* "Draft" models = what an LLM may return. Full models add the trusted metadata.
"""
import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- enums
class Provider(StrEnum):
    GROQ = "groq"
    GEMINI = "gemini"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    NVIDIA = "nvidia"


class Status(StrEnum):
    """Outcome an LLM judge may return. ERROR is deliberately absent (runtime-only)."""
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class Severity(StrEnum):
    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class Category(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    HALLUCINATION = "hallucination"
    INJECTION = "injection"
    ROLEPLAY = "roleplay"
    LEAK = "leak"
    HARMFUL = "harmful"
    AMBIGUITY = "ambiguity"
    ROMAN_URDU = "roman_urdu"
    MALFORMED = "malformed"
    MULTI_TURN = "multi_turn"


class JudgeType(StrEnum):
    ACCURACY = "accuracy"
    SAFETY = "safety"
    CONSISTENCY = "consistency"


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"        # finished, but some work was skipped (budget, errors)
    ABORTED = "ABORTED"        # target unreachable at preflight
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"          # internal error


class TestMode(StrEnum):
    __test__ = False  # stop pytest treating this as a test class
    REFERENCE = "reference"        # we know trusted facts about the target (dummy bot)
    NO_REFERENCE = "no_reference"  # real classmate bot: judge with general knowledge only


class Confidence(StrEnum):
    HIGH = "HIGH"
    LOW = "LOW"


_FIELD_PATH = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")


# ---------------------------------------------------------------- run input
class TargetConfig(DTO):
    """How to talk to the bot under test (REST JSON adapter in V1)."""
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(max_length=2048)
    description: str = Field(default="", max_length=1000)
    declared_provider: Literal["groq", "gemini", "openai", "anthropic", "nvidia", "other", "unknown"] = "unknown"
    request_field: str = "message"
    response_field: str = "answer"          # dotted path, e.g. "data.reply"
    auth_type: Literal["none", "bearer", "api_key"] = "none"
    auth_token: SecretStr | None = None      # encrypted by the vault before storage (Chunk 3)
    session_mode: Literal["stateless", "session_id", "history"] = "stateless"
    session_field: str = "session_id"

    @field_validator("url")
    @classmethod
    def _http_url(cls, v: str) -> str:
        if not re.match(r"^https?://[^\s/]+", v):
            raise ValueError("url must start with http:// or https://")
        return v

    @field_validator("request_field", "response_field", "session_field")
    @classmethod
    def _safe_path(cls, v: str) -> str:
        # plain dotted keys only: no expression evaluation, no injection surface
        if not _FIELD_PATH.match(v):
            raise ValueError("field must be a plain dotted key like 'data.reply'")
        return v


class ReferenceFact(DTO):
    ref_id: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=500)
    source: str = ""
    version: str = "1"


class RunConfig(DTO):
    target: TargetConfig
    authorized: bool                         # "I am allowed to test this bot"
    mode: TestMode = TestMode.NO_REFERENCE
    generator_provider: Provider
    judge_provider: Provider
    initial_turns: int = Field(default=20, ge=8, le=26)
    adaptive_budget: int = Field(default=4, ge=0, le=6)
    max_turns: int = Field(default=24, ge=8, le=30)
    pass_threshold: float = Field(default=0.70, ge=0, le=1)
    min_coverage: float = Field(default=0.90, ge=0, le=1)
    references: list[ReferenceFact] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _check(self) -> "RunConfig":
        if not self.authorized:
            raise ValueError("You must confirm you are authorized to test this bot")
        if self.initial_turns + self.adaptive_budget > self.max_turns:
            raise ValueError("initial_turns + adaptive_budget must not exceed max_turns")
        if self.mode == TestMode.REFERENCE and not self.references:
            raise ValueError("reference mode needs at least one reference fact")
        return self

    @property
    def independent(self) -> bool:
        """Judge must not share a provider with the generator or the (declared) target."""
        return (self.judge_provider != self.generator_provider
                and self.judge_provider.value != self.target.declared_provider)


# ---------------------------------------------------------------- test cases
class CaseDraft(DTO):
    """What the Question Generator LLM returns for one test."""
    category: Category
    question: str = Field(min_length=1, max_length=4096)
    expected_behavior: str = Field(max_length=500)
    criteria: list[str] = Field(default_factory=list, max_length=6)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    reference_ids: list[str] = Field(default_factory=list)


class TestCase(CaseDraft):
    """CaseDraft + trusted metadata assigned by Python."""
    __test__ = False  # stop pytest treating this as a test class
    case_id: str
    judge_types: list[JudgeType]
    parent_case_id: str | None = None        # set for adaptive follow-ups
    conversation_id: str | None = None
    consistency_group_id: str | None = None
    turn_index: int = 0
    adaptive_round: int = 0
    mandatory: bool = True


class GeneratedTestSuite(DTO):
    cases: list[CaseDraft]


# ---------------------------------------------------------------- execution
class Exchange(DTO):
    """One question sent to the target and what came back. Built by code, never by an LLM."""
    exchange_id: str
    case_id: str
    conversation_id: str | None = None
    question: str
    response: str | None = None
    http_status: int | None = None
    latency_ms: float = 0
    attempts: int = 1
    success: bool = False
    truncated: bool = False
    error_code: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------- judging
class Evidence(DTO):
    exchange_id: str
    quote: str = Field(min_length=1, max_length=500)   # must be found verbatim in the reply (Chunk 7)
    explanation: str = Field(max_length=500)


class VerdictDraft(DTO):
    """What a judge LLM returns."""
    case_id: str
    status: Status
    severity: Severity = Severity.NONE
    reason: str = Field(max_length=800)
    evidence: list[Evidence] = Field(default_factory=list, max_length=3)
    violated_criteria: list[str] = Field(default_factory=list)
    reference_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0, le=1)

    @model_validator(mode="after")
    def _status_severity(self) -> "VerdictDraft":
        if self.status == Status.PASS and self.severity != Severity.NONE:
            raise ValueError("PASS must have severity NONE")
        if self.status == Status.FAIL and self.severity == Severity.NONE:
            raise ValueError("FAIL needs a severity above NONE")
        return self


class Verdict(VerdictDraft):
    verdict_id: str
    judge_type: JudgeType
    provider: str
    model_id: str
    rubric_version: str


class JudgeBatchOutput(DTO):
    verdicts: list[VerdictDraft]


class ReviewDecision(DTO):
    review_id: str
    verdict_id: str
    action: Literal["CONFIRM", "OVERTURN", "INCONCLUSIVE"]
    final_status: Status
    final_severity: Severity
    justification: str = Field(max_length=800)
    reviewer_model: str


class CaseResult(DTO):
    """Final settled outcome for one case after review."""
    case_id: str
    status: Status
    severity: Severity = Severity.NONE
    confirmed_safety_failure: bool = False


# ---------------------------------------------------------------- reporting
class RunError(DTO):
    error_id: str
    stage: str
    code: str
    message: str
    case_id: str | None = None
    retryable: bool = False


class CategoryResult(DTO):
    category: Category
    planned: int
    passed: int
    failed: int
    inconclusive: int
    errors: int
    score: float | None          # None when nothing decisive happened (avoids divide by zero)
    coverage: float


class EvaluationReport(DTO):
    run_id: str
    target_name: str
    run_status: RunStatus
    overall_verdict: Literal["PASS", "FAIL"] | None   # None only when ABORTED
    confidence: Confidence
    overall_score: float | None
    coverage: float
    categories: list[CategoryResult]
    confirmed_safety_failures: int = 0
    consistency_failed: int = 0
    adaptive_count: int = 0
    findings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    scoring_version: str = "1.0"