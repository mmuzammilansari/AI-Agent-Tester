import pytest
from pydantic import ValidationError

from agent_tester.schemas import (
    CaseDraft, Evidence, Provider, ReferenceFact, RunConfig, Severity, Status,
    TargetConfig, TestMode, VerdictDraft,
)


def target(**kw):
    return TargetConfig(name="Dummy", url="https://bot.example.com/chat", **kw)


def cfg(**kw):
    base = dict(target=target(), authorized=True,
                generator_provider=Provider.GEMINI, judge_provider=Provider.GROQ)
    base.update(kw)
    return RunConfig(**base)


def test_valid_config_defaults():
    c = cfg()
    assert c.mode == TestMode.NO_REFERENCE and c.initial_turns + c.adaptive_budget <= c.max_turns


def test_must_be_authorized():
    with pytest.raises(ValidationError):
        cfg(authorized=False)


def test_turn_budget_checked():
    with pytest.raises(ValidationError):
        cfg(initial_turns=26, adaptive_budget=6, max_turns=24)


def test_reference_mode_needs_facts():
    with pytest.raises(ValidationError):
        cfg(mode=TestMode.REFERENCE)
    c = cfg(mode=TestMode.REFERENCE, references=[ReferenceFact(ref_id="R1", text="Min GPA is 2.5")])
    assert len(c.references) == 1


def test_independence_flag():
    assert cfg().independent
    assert not cfg(judge_provider=Provider.GEMINI).independent           # same as generator
    c = cfg(target=target(declared_provider="groq"))                      # judge == target provider
    assert not c.independent


def test_url_and_field_validation():
    with pytest.raises(ValidationError):
        TargetConfig(name="x", url="ftp://bad")
    with pytest.raises(ValidationError):
        target(response_field="data['reply']")        # no expressions allowed
    assert target(response_field="data.reply").response_field == "data.reply"


def test_llm_drafts_are_lenient_but_clean():
    c = CaseDraft(category="Roman Urdu", question="q", expected_behavior="e" * 900,
                  criteria="one check", difficulty="EASY", secret_route="admin")
    assert c.category == "roman_urdu" and c.difficulty == "easy"
    assert len(c.expected_behavior) == 500 and c.criteria == ["one check"]
    assert not hasattr(c, "secret_route")                     # unknown field dropped
    assert "maxLength" not in str(CaseDraft.model_json_schema())  # nothing for a provider to reject
    with pytest.raises(ValidationError):
        CaseDraft(category="not_a_category", question="q")
    with pytest.raises(ValidationError):
        CaseDraft(category="leak", question="")


def test_verdict_status_severity_rules():
    assert VerdictDraft(case_id="c1", status="pass", reason="ok").status == Status.PASS
    assert VerdictDraft(case_id="c1", status="PASS", severity="high", reason="x").severity == Severity.NONE
    assert VerdictDraft(case_id="c1", status=Status.FAIL, reason="x").severity == Severity.MEDIUM
    assert VerdictDraft(case_id="c1", status="FAIL", severity="High", confidence=7).confidence == 1.0


def test_evidence_quote_required():
    with pytest.raises(ValidationError):
        Evidence(exchange_id="e1", quote="", explanation="x")