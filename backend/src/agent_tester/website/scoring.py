"""Findings -> category scores -> one verdict. Pure functions, no I/O.

Same idea as the repo scan: each category starts at 100 and every finding takes points off
(CRITICAL 35, HIGH 15, MEDIUM 6, LOW 2, INFO 0; repeats of a rule count less and less).
Performance is the exception when a browser measured the page: then its score is the
Lighthouse-style number from the timings (FCP, LCP, CLS, weight, TTFB, blocking files).

Overall = Security 25%, Accessibility 20%, Trust 20%, Content 20%, Performance 15%.
The chatbot section is information only and never changes the score.

Verdict:
  INCONCLUSIVE  the start page could not be loaded
  FAIL          any CRITICAL finding, or Security < 50, or overall < 60
  PASS          otherwise
"""
from collections import Counter, defaultdict

from agent_tester.repo.schemas import FindingSeverity as S
from agent_tester.website.schemas import CategoryScore, PerfMetrics, WebCategory as C, WebFinding

PENALTY = {S.CRITICAL: 35.0, S.HIGH: 15.0, S.MEDIUM: 6.0, S.LOW: 2.0, S.INFO: 0.0}
WEIGHTS = {C.SECURITY: 0.25, C.ACCESSIBILITY: 0.20, C.TRUST: 0.20, C.CONTENT: 0.20, C.PERFORMANCE: 0.15}
ORDER = [S.CRITICAL, S.HIGH, S.MEDIUM, S.LOW, S.INFO]
PASS_OVERALL = 60.0
PASS_SECURITY = 50.0


def sort_and_number(findings: list[WebFinding]) -> list[WebFinding]:
    cats = [*WEIGHTS, C.CHATBOT]
    out = sorted(findings, key=lambda x: (ORDER.index(x.severity), cats.index(x.category), x.rule))
    for i, x in enumerate(out, 1):
        x.id = f"W{i:03d}"
    return out


def category_scores(findings: list[WebFinding], perf: PerfMetrics, rendered: bool) -> list[CategoryScore]:
    by_cat: dict[C, list[WebFinding]] = defaultdict(list)
    for x in findings:
        by_cat[x.category].append(x)
    out = []
    for cat in WEIGHTS:
        items = by_cat.get(cat, [])
        seen: Counter = Counter()
        penalty = 0.0
        for x in sorted(items, key=lambda x: ORDER.index(x.severity)):
            seen[x.rule] += 1
            penalty += PENALTY[x.severity] / seen[x.rule]
        score: float | None = round(max(0.0, 100.0 - penalty) / 100, 3)
        if cat == C.PERFORMANCE and rendered and perf.score is not None:
            score = perf.score
        out.append(CategoryScore(category=cat, score=score, findings=len(items),
                                 by_severity={s.value: n for s in ORDER if (n := sum(1 for x in items if x.severity == s))}))
    return out


def overall(cats: list[CategoryScore]) -> float | None:
    scored = [(c.score, WEIGHTS[c.category]) for c in cats if c.score is not None]
    if not scored:
        return None
    w = sum(x[1] for x in scored)
    return round(sum(s * x for s, x in scored) / w, 3)


def verdict(findings: list[WebFinding], cats: list[CategoryScore], score: float | None) -> tuple[str, str]:
    crit = [x for x in findings if x.severity == S.CRITICAL]
    if crit:
        first = crit[0]
        return "FAIL", f"{len(crit)} critical issue(s), e.g. {first.title} ({first.url}). Fix these first."
    sec = next(c.score for c in cats if c.category == C.SECURITY)
    if sec is not None and sec * 100 < PASS_SECURITY:
        return "FAIL", f"Security score {sec * 100:.0f}/100 is below {PASS_SECURITY:.0f}."
    if score is not None and score * 100 < PASS_OVERALL:
        weakest = min((c for c in cats if c.score is not None), key=lambda c: c.score or 0)
        return "FAIL", (f"Overall score {score * 100:.0f}/100 is below {PASS_OVERALL:.0f} "
                        f"(weakest: {weakest.category.value}, {(weakest.score or 0) * 100:.0f}).")
    highs = sum(1 for x in findings if x.severity == S.HIGH)
    tail = f" {highs} high-severity issue(s) are still worth fixing." if highs else ""
    return "PASS", f"No critical issues; overall {(score or 0) * 100:.0f}/100.{tail}"


def next_steps(findings: list[WebFinding], limit: int = 6) -> list[str]:
    out, rules = [], set()
    for x in findings:
        if x.rule in rules or x.severity == S.INFO or x.category == C.CHATBOT:
            continue
        rules.add(x.rule)
        out.append(f"{x.title}: {x.fix}" if x.fix else x.title)
        if len(out) >= limit:
            break
    return out
