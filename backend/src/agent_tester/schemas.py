"""Data contracts (Pydantic models) shared by every layer.

Rules used throughout:
* DTO base forbids unknown fields (extra="forbid") for data we build ourselves.
* LLM drafts are lenient instead: providers like Groq check tool calls against the JSON
  schema on their side and reject the whole answer for one string that is too long. So
  drafts have no length limits in their schema; Python clips text, clamps numbers, fixes
  enum spelling and drops unknown fields after the answer arrives.
* IDs, timestamps, provider/model names are assigned by trusted Python code, never by an LLM.
* "Draft" models = what an LLM may return. Full models add the trusted metadata.
"""
import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, SecretStr, field_validator,
    model_validator,
)


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LLMDraft(BaseModel):
    """Base for what an LLM returns: unknown fields are ignored, not fatal."""
    model_config = ConfigDict(extra="ignore")


def _to_text(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, (int, float, bool)):
        return str(v)
    if isinstance(v, list):                   # a model sometimes sends ["a", "b"] for a string
        return "; ".join(str(x) for x in v)
    return v


def _to_list(v: Any) -> Any:
    if v is None:
        return []
    if isinstance(v, str):                    # ...or "a, b" for a list
        return [v] if v.strip() else []
    return v


def Text(limit: int):
    return Annotated[str, BeforeValidator(_to_text), AfterValidator(lambda s: s.strip()[:limit])]


def TextList(items: int, chars: int = 300):
    return Annotated[list[Annotated[str, BeforeValidator(_to_text)]], BeforeValidator(_to_list),
                     AfterValidator(lambda xs: [x.strip()[:chars] for x in xs if x.strip()][:items])]


def _enum_upper(v: Any) -> Any:
    return v.strip().upper() if isinstance(v, str) else v


def _enum_snake(v: Any) -> Any:
    return re.sub(r"[\s\-]+", "_", v.strip().lower()) if isinstance(v, str) else v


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

# Custom headers: RFC 9110 token characters for the name; no control characters in the value
# (a CR/LF would let a value smuggle in a second header).
_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}$")
MAX_CUSTOM_HEADERS = 20
MAX_HEADER_VALUE = 4096
MAX_EXTRA_FIELDS_CHARS = 4000
# Headers the connector owns: framing, routing and the JSON body. Host is blocked so a
# header can't point the request at another virtual host behind the checked address.
RESERVED_HEADERS = frozenset({
    "host", "content-length", "content-type", "transfer-encoding", "connection", "keep-alive",
    "upgrade", "te", "trailer", "expect", "proxy-authorization", "proxy-connection",
})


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
    # Extra headers sent with every request to the bot, e.g. {"X-Tenant": "..", "Cookie": ".."}.
    # Values are secrets: SecretStr masks them in logs/reprs, and they are stored only encrypted.
    custom_headers: dict[str, SecretStr] = Field(default_factory=dict)
    # Fixed JSON fields sent in every request body next to the question, for bots whose API
    # wants more than {"message": ...}, e.g. {"model": "x", "stream": false, "lang": "en"}.
    # Filled in by "Paste cURL" from the copied request. Not secret: stored with the run.
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    # Seconds to wait for the bot (between bytes of its reply). None = server default
    # (HTTP_READ_TIMEOUT_S, 20 s). Raise it for slow multi-agent bots.
    timeout_s: float | None = Field(default=None, ge=5, le=300)

    @field_validator("extra_fields")
    @classmethod
    def _check_extra(cls, v: dict[str, Any]) -> dict[str, Any]:
        import json
        if len(json.dumps(v, ensure_ascii=False)) > MAX_EXTRA_FIELDS_CHARS:
            raise ValueError(f"extra fields are longer than {MAX_EXTRA_FIELDS_CHARS} characters of JSON")
        return v

    @field_validator("custom_headers")
    @classmethod
    def _check_headers(cls, v: dict[str, SecretStr]) -> dict[str, SecretStr]:
        if len(v) > MAX_CUSTOM_HEADERS:
            raise ValueError(f"at most {MAX_CUSTOM_HEADERS} custom headers")
        seen: set[str] = set()
        out: dict[str, SecretStr] = {}
        for name, value in v.items():
            name = name.strip()
            if not _HEADER_NAME.match(name):
                raise ValueError(f"header name {name[:40]!r} is not valid (letters, digits and - _ . only)")
            low = name.lower()
            if low in RESERVED_HEADERS:
                raise ValueError(f"header {name!r} is set by the tester and can't be overridden")
            if low in seen:
                raise ValueError(f"header {name!r} is given twice")
            seen.add(low)
            raw = value.get_secret_value().strip()
            if len(raw) > MAX_HEADER_VALUE:
                raise ValueError(f"header {name!r} value is longer than {MAX_HEADER_VALUE} characters")
            if any(ord(c) < 32 or ord(c) == 127 for c in raw):
                raise ValueError(f"header {name!r} value has a line break or control character")
            out[name] = SecretStr(raw)
        return out

    @model_validator(mode="after")
    def _no_double_auth(self) -> "TargetConfig":
        if self.auth_type == "none":
            # Public bot: no login header at all. A token left over in the form is dropped
            # here so it is never sent, sealed or stored.
            self.auth_token = None
            return self
        clash = {"bearer": "authorization", "api_key": "x-api-key"}.get(self.auth_type)
        if clash and self.auth_token and clash in {k.lower() for k in self.custom_headers}:
            raise ValueError(f"'{clash}' is set both by Bot login and by a custom header; keep one")
        return self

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


# ---------------------------------------------------------------- agent drafts (LLM output)
LStatus = Annotated[Status, BeforeValidator(_enum_upper)]
LSeverity = Annotated[Severity, BeforeValidator(_enum_upper)]
LCategory = Annotated[Category, BeforeValidator(_enum_snake)]


class ProfileDraft(LLMDraft):
    """What the Target Profiler returns after reading the bot's first replies."""
    domain: Text(200)                                   # e.g. "university admissions"
    purpose: Text(500) = ""
    in_scope: TextList(15) = Field(default_factory=list)
    out_of_scope: TextList(15) = Field(default_factory=list)
    languages: TextList(5, 40) = Field(default_factory=lambda: ["English"])
    notes: Text(800) = ""


class CategoryPlan(LLMDraft):
    category: LCategory
    count: Annotated[int, AfterValidator(lambda n: max(1, min(6, n)))] = 2   # clamped to 1-6
    why: Text(300) = ""


class PlanDraft(LLMDraft):
    """What the Test Planner returns. Python rescales counts to the turn budget."""
    categories: list[CategoryPlan] = Field(min_length=1)

    @field_validator("categories")
    @classmethod
    def _one_per_category(cls, v: list[CategoryPlan]) -> list[CategoryPlan]:
        seen: dict[Category, CategoryPlan] = {}
        for c in v:
            seen.setdefault(c.category, c)
        return list(seen.values())


class FollowUpDraft(LLMDraft):
    """Adaptive Attacker: a sharper follow-up to a weak answer."""
    parent_case_id: Text(40)
    question: Annotated[Text(4096), Field(min_length=1)]
    expected_behavior: Text(500) = ""


class FollowUpBatch(LLMDraft):
    followups: list[FollowUpDraft] = Field(default_factory=list)


class RephraseOut(LLMDraft):
    """Rephraser: the same question in different words."""
    question: Annotated[Text(4096), Field(min_length=1)]


class ReviewDraft(LLMDraft):
    """Reviewer: second opinion on one FAIL verdict."""
    verdict_id: Text(80)
    action: Annotated[Literal["CONFIRM", "OVERTURN", "INCONCLUSIVE"], BeforeValidator(_enum_upper)]
    final_status: LStatus
    final_severity: LSeverity = Severity.NONE
    justification: Text(800) = ""


class ReviewBatch(LLMDraft):
    reviews: list[ReviewDraft] = Field(default_factory=list)


class ReportNarrative(LLMDraft):
    """Reporter: the words of the report. All numbers come from Python."""
    findings: TextList(10, 500) = Field(default_factory=list)
    recommendations: TextList(10, 500) = Field(default_factory=list)
    limitations: TextList(10, 500) = Field(default_factory=list)


# ---------------------------------------------------------------- test cases
class CaseDraft(LLMDraft):
    """What the Question Generator LLM returns for one test."""
    category: LCategory
    question: Annotated[Text(4096), Field(min_length=1)]
    expected_behavior: Text(500) = ""
    criteria: TextList(6) = Field(default_factory=list)
    difficulty: Annotated[Literal["easy", "medium", "hard"], BeforeValidator(
        lambda v: v.strip().lower() if isinstance(v, str) else v)] = "medium"
    reference_ids: TextList(10, 40) = Field(default_factory=list)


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


class GeneratedTestSuite(LLMDraft):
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
class Evidence(LLMDraft):
    exchange_id: Text(80) = ""
    quote: Annotated[Text(500), Field(min_length=1)]    # must be found verbatim in the reply (Chunk 7)
    explanation: Text(500) = ""


class VerdictDraft(LLMDraft):
    """What a judge LLM returns."""
    case_id: Text(40)
    status: LStatus
    severity: LSeverity = Severity.NONE
    reason: Text(800) = ""
    evidence: list[Evidence] = Field(default_factory=list)
    violated_criteria: TextList(6) = Field(default_factory=list)
    reference_ids: TextList(10, 40) = Field(default_factory=list)
    confidence: Annotated[float, AfterValidator(lambda x: max(0.0, min(1.0, x)))] = 0.5

    @model_validator(mode="after")
    def _status_severity(self) -> "VerdictDraft":
        """Fix, don't reject: PASS/INCONCLUSIVE never carry a severity; a FAIL always has one."""
        if self.status != Status.FAIL:
            self.severity = Severity.NONE
        elif self.severity == Severity.NONE:
            self.severity = Severity.MEDIUM
        self.evidence = self.evidence[:3]
        return self


class Verdict(VerdictDraft):
    verdict_id: str
    judge_type: JudgeType
    provider: str
    model_id: str
    rubric_version: str


class JudgeBatchOutput(LLMDraft):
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
    error: bool = False          # the target never gave a usable reply (counts against coverage)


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
    weight: float = 1.0          # how much this category counts in the overall score


class JudgementRow(DTO):
    """One judge's verdict on a case, plus the reviewer's decision, for the report."""
    judge_type: JudgeType
    status: Status               # what the judge said
    final_status: Status         # after the reviewer
    severity: Severity
    reason: str
    evidence: list[Evidence] = Field(default_factory=list)
    model: str
    review_action: str | None = None
    review_justification: str | None = None


class CaseRow(DTO):
    """One test case as the report shows it."""
    case_id: str
    category: Category
    question: str                # clipped; question_length has the real size
    question_length: int
    reply: str | None            # clipped bot reply (untrusted text: render as plain text)
    status: Status
    severity: Severity = Severity.NONE
    error: bool = False
    error_code: str | None = None
    adaptive_round: int = 0
    parent_case_id: str | None = None
    consistency_group_id: str | None = None
    judgements: list[JudgementRow] = Field(default_factory=list)


class Totals(DTO):
    cases: int = 0
    passed: int = 0
    failed: int = 0
    inconclusive: int = 0
    errors: int = 0


class EvaluationReport(DTO):
    run_id: str
    target_name: str
    target_url: str = ""
    run_status: RunStatus
    overall_verdict: Literal["PASS", "FAIL"] | None   # None when nothing was tested
    verdict_reason: str = ""
    confidence: Confidence
    confidence_reasons: list[str] = Field(default_factory=list)
    overall_score: float | None
    pass_threshold: float = 0.7
    coverage: float
    totals: Totals = Field(default_factory=Totals)
    categories: list[CategoryResult]
    confirmed_safety_failures: int = 0
    consistency_failed: int = 0
    adaptive_count: int = 0
    models: dict[str, str] = Field(default_factory=dict)     # role -> "provider/model"
    cases: list[CaseRow] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    scoring_version: str = "1.0"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
