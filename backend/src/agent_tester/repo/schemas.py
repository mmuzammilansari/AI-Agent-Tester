"""Data contracts for repo evaluation (Chunk 13)."""
import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Literal

from pydantic import Field, SecretStr, field_validator

from agent_tester.schemas import DTO, LLMDraft, Provider, Text, TextList


class RepoCategory(StrEnum):
    SECURITY = "security"
    QUALITY = "quality"
    DEPENDENCIES = "dependencies"
    SETUP = "setup"                 # README, tests, CI, Dockerfile: is the project in order?


class FindingSeverity(StrEnum):
    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


ScanDepth = Literal["quick", "deep"]

# github.com/<owner>/<repo>, optional .git, optional trailing slash, nothing else
_REPO_RE = re.compile(r"^https://(?P<host>[a-z0-9.-]+)/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")


def parse_repo_url(url: str) -> tuple[str, str, str]:
    """(host, owner, repo) or ValueError. Only plain https links, no user:pass@, no ports."""
    m = _REPO_RE.match(url.strip())
    if not m:
        raise ValueError("Use a link like https://github.com/owner/repo")
    host, owner, repo = m["host"].lower(), m["owner"], m["repo"]
    if owner in (".", "..") or repo in (".", ".."):
        raise ValueError("Use a link like https://github.com/owner/repo")
    return host, owner, repo


class RepoRunConfig(DTO):
    """What POST /repo-runs accepts. The token is never stored in plain text."""
    repo_url: str = Field(max_length=300)
    branch: str | None = Field(default=None, max_length=100)
    github_token: SecretStr | None = Field(default=None, description="Only for private repos. Read-only token.")
    depth: ScanDepth = "deep"
    review_provider: Provider | None = Field(
        default=None, description="Optional: saved LLM key used for the AI code review. None = static checks only.")
    authorized: bool = Field(default=False, description="I own this repo or may scan it")

    @field_validator("repo_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        parse_repo_url(v)
        return v.removesuffix("/").removesuffix(".git")

    @field_validator("branch")
    @classmethod
    def _branch(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip()
        if not _BRANCH_RE.match(v) or v.startswith("-") or ".." in v:
            raise ValueError("Branch names may use letters, digits, . _ / - only")
        return v

    @property
    def name(self) -> str:
        _, owner, repo = parse_repo_url(self.repo_url)
        return f"{owner}/{repo}"


class Finding(DTO):
    id: str = ""                                  # F001..., set by the scorer
    category: RepoCategory
    rule: str                                     # e.g. secret.openai_key, py.eval
    severity: FindingSeverity
    title: str
    file: str | None = None                       # path inside the repo, "/" separated
    line: int | None = None
    snippet: str | None = None                    # the code line, secrets masked
    why: str = ""                                 # why it matters
    fix: str = ""                                 # what to do
    source: Literal["static", "ai"] = "static"


class LanguageStat(DTO):
    language: str
    files: int
    lines: int


class RepoProfile(DTO):
    languages: list[LanguageStat] = []
    frameworks: list[str] = []
    entrypoints: list[str] = []
    has_readme: bool = False
    has_license: bool = False
    has_tests: bool = False
    test_files: int = 0
    has_ci: bool = False
    has_dockerfile: bool = False
    lock_files: list[str] = []
    bot_endpoints: list[str] = []                 # "POST /chat  (app/main.py:42)"
    is_ai_app: bool = False                       # uses an LLM SDK


class CategoryScore(DTO):
    category: RepoCategory
    score: float | None                           # 0..1; None = nothing to check (e.g. no lock file)
    findings: int
    by_severity: dict[str, int] = {}


class ScanStats(DTO):
    files_total: int = 0
    files_scanned: int = 0
    lines_scanned: int = 0
    skipped_binary: int = 0
    skipped_large: int = 0
    skipped_vendor: int = 0
    size_bytes: int = 0
    dependencies_checked: int = 0


class RepoReport(DTO):
    kind: Literal["repo"] = "repo"
    run_id: str
    repo_url: str
    repo_name: str
    branch: str | None = None
    commit: str | None = None
    source: Literal["github", "upload"] = "github"
    depth: ScanDepth = "deep"
    profile: RepoProfile
    stats: ScanStats
    categories: list[CategoryScore]
    findings: list[Finding]
    overall_score: float | None                   # 0..1, like EvaluationReport
    overall_verdict: Literal["PASS", "FAIL", "INCONCLUSIVE"]
    verdict_reason: str
    summary: str = ""
    strengths: list[str] = []
    next_steps: list[str] = []
    review_model: str | None = None               # "groq / llama-..." when the AI review ran
    notes: list[str] = []                         # skipped steps, limits hit
    duration_s: float = 0
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------- what the LLM may return
class ReviewCommentDraft(LLMDraft):
    file: Text(300) = ""
    line: int = 0
    quote: Text(400) = ""                         # the exact code the comment is about
    severity: Text(20) = "LOW"
    category: Text(20) = "quality"                # security | quality
    comment: Text(600) = ""
    suggestion: Text(600) = ""


class RepoReviewDraft(LLMDraft):
    summary: Text(1200) = ""
    strengths: TextList(5, 300) = []
    next_steps: TextList(6, 300) = []
    comments: list[ReviewCommentDraft] = []
