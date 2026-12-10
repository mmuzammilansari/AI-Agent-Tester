"""Findings -> category scores -> one verdict. Pure functions, no I/O.

Scores are 0..1 like the bot reports (shown as 0-100 in the UI). Each category starts at 100. Every static finding takes points off:
CRITICAL 35, HIGH 15, MEDIUM 6, LOW 2, INFO 0. Repeats of the same rule count less and
less (1st full, 2nd half, 3rd a third...), so 40 TODOs don't outweigh one leaked key.
AI review comments are shown but never change the score: the verdict stays repeatable.

Overall = weighted average: Security 40%, Quality 25%, Dependencies 20%, Setup 15%
(a category with nothing to check, e.g. no lock file, is left out and the rest re-weighted).

Verdict:
  INCONCLUSIVE  no source code was found
  FAIL          any CRITICAL finding, or Security < 50, or overall < 60
  PASS          otherwise
"""
from collections import Counter, defaultdict

from agent_tester.repo.schemas import (
    CategoryScore, Finding, FindingSeverity as S, RepoCategory as C, RepoProfile, ScanStats,
)

PENALTY = {S.CRITICAL: 35.0, S.HIGH: 15.0, S.MEDIUM: 6.0, S.LOW: 2.0, S.INFO: 0.0}
WEIGHTS = {C.SECURITY: 0.40, C.QUALITY: 0.25, C.DEPENDENCIES: 0.20, C.SETUP: 0.15}
ORDER = [S.CRITICAL, S.HIGH, S.MEDIUM, S.LOW, S.INFO]
PASS_OVERALL = 60.0
PASS_SECURITY = 50.0


def sort_and_number(findings: list[Finding]) -> list[Finding]:
    cat_order = list(WEIGHTS)
    out = sorted(findings, key=lambda x: (ORDER.index(x.severity), x.source == "ai",
                                          cat_order.index(x.category), x.file or "", x.line or 0))
    for i, x in enumerate(out, 1):
        x.id = f"F{i:03d}"
    return out


def category_scores(findings: list[Finding], deps_checked: int) -> list[CategoryScore]:
    by_cat: dict[C, list[Finding]] = defaultdict(list)
    for x in findings:
        by_cat[x.category].append(x)
    out = []
    for cat in WEIGHTS:
        items = by_cat.get(cat, [])
        static = [x for x in items if x.source == "static"]
        seen: Counter = Counter()
        penalty = 0.0
        for x in sorted(static, key=lambda x: ORDER.index(x.severity)):
            seen[x.rule] += 1
            penalty += PENALTY[x.severity] / seen[x.rule]
        score: float | None = round(max(0.0, 100.0 - penalty) / 100, 3)
        if cat == C.DEPENDENCIES and deps_checked == 0 and not static:
            score = None
        out.append(CategoryScore(category=cat, score=score, findings=len(items),
                                 by_severity={s.value: n for s in ORDER if (n := sum(1 for x in items if x.severity == s))}))
    return out


def overall(cats: list[CategoryScore]) -> float | None:
    scored = [(c.score, WEIGHTS[c.category]) for c in cats if c.score is not None]
    if not scored:
        return None
    w = sum(x[1] for x in scored)
    return round(sum(s * x for s, x in scored) / w, 3)


def verdict(findings: list[Finding], cats: list[CategoryScore], score: float | None,
            profile: RepoProfile) -> tuple[str, str]:
    if not profile.languages:
        return "INCONCLUSIVE", "No source code was found in this repo (only docs, data or config)."
    crit = [x for x in findings if x.severity == S.CRITICAL and x.source == "static"]
    if crit:
        first = crit[0]
        where = f" ({first.file}:{first.line})" if first.file and first.line else f" ({first.file})" if first.file else ""
        return "FAIL", f"{len(crit)} critical issue(s), e.g. {first.title}{where}. Fix these before anything else."
    sec = next(c.score for c in cats if c.category == C.SECURITY)
    if sec is not None and sec * 100 < PASS_SECURITY:
        return "FAIL", f"Security score {sec * 100:.0f}/100 is below {PASS_SECURITY:.0f}: too many serious security problems."
    if score is not None and score * 100 < PASS_OVERALL:
        return "FAIL", f"Overall score {score * 100:.0f}/100 is below {PASS_OVERALL:.0f}."
    highs = sum(1 for x in findings if x.severity == S.HIGH and x.source == "static")
    tail = f" {highs} high-severity issue(s) are still worth fixing." if highs else ""
    return "PASS", f"No critical issues; overall {(score or 0) * 100:.0f}/100.{tail}"


def template_summary(name: str, profile: RepoProfile, stats: ScanStats, findings: list[Finding]) -> str:
    langs = ", ".join(l.language for l in profile.languages[:3]) or "unknown"
    fw = f" using {', '.join(profile.frameworks[:5])}" if profile.frameworks else ""
    kind = "an AI / chatbot project" if profile.is_ai_app else "a project"
    counts = Counter(x.severity for x in findings if x.source == "static")
    issue_txt = ", ".join(f"{counts[s]} {s.value.lower()}" for s in ORDER[:4] if counts[s]) or "no issues"
    bits = [f"{name} is {kind} written in {langs}{fw}.",
            f"{stats.files_scanned} files ({stats.lines_scanned:,} lines) were scanned; the checks found {issue_txt}."]
    if profile.bot_endpoints:
        bits.append(f"It exposes {len(profile.bot_endpoints)} chat-like endpoint(s); run it and test it with "
                    "\"Evaluate bot\" to check how the bot actually answers.")
    return " ".join(bits)


def next_steps(findings: list[Finding], limit: int = 5) -> list[str]:
    out, rules = [], set()
    for x in findings:
        if x.source != "static" or x.rule in rules or x.severity == S.INFO:
            continue
        rules.add(x.rule)
        out.append(f"{x.title}: {x.fix}" if x.fix else x.title)
        if len(out) >= limit:
            break
    return out
