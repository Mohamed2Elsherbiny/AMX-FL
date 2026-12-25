from __future__ import annotations

import pytest

from amxfl.core.context import AgentContext
from amxfl.core.contracts import EvidenceItem
from amxfl.core.state import SessionState
from amxfl.policies.interventions import load_default_catalog
from amxfl.validation.checks import AnswerLeakageCheck, ResponseCheck
from amxfl.validation.models import CheckResult, ResponseValidationRequest
from amxfl.validation.validator import CompositeResponseValidator
from tests.helpers import make_assessment

CATALOG = load_default_catalog()


def _session() -> SessionState:
    return SessionState(
        session_id="s1",
        environment="collaborative",
        learning_objective="Solve 2x + 3 = 11",
        activity="discussion",
        participant_ids=("student_01", "student_02"),
    )


def _evidence() -> tuple[EvidenceItem, ...]:
    return (
        EvidenceItem(
            evidence_id="ev-1",
            content="Subtract the same quantity from both sides of an equation.",
            source_id="textbook:algebra:1",
            source_type="learning_material",
            relevance_score=0.9,
        ),
    )


def _request(
    *,
    intervention_id: str = "rar.reflective_questioning",
    draft: str = "What operation would remove the constant term?",
    assessment=None,
    evidence: tuple[EvidenceItem, ...] = _evidence(),
    answer_keys: tuple[str, ...] = ("4",),
    constraints: dict | None = None,
) -> ResponseValidationRequest:
    context = AgentContext(
        trace_id="tr1",
        session=_session(),
        evidence=evidence,
    )
    return ResponseValidationRequest(
        trace_id="tr1",
        session_id="s1",
        intervention=CATALOG.get(intervention_id),
        assessment=assessment or make_assessment(recommended=intervention_id),
        draft_text=draft,
        context=context,
        answer_keys=answer_keys,
        constraints=constraints or {"max_response_chars": 1200},
    )


def test_intended_intervention_requires_question_for_reflective_questioning() -> None:
    validator = CompositeResponseValidator()
    import asyncio

    bad = asyncio.run(
        validator.validate(
            _request(draft="Try subtracting three from both sides.")
        )
    )
    assert not bad.valid
    assert any(
        c.check_id == "intended_intervention" and c.code == "expected_question"
        for c in bad.checks
    )

    good = asyncio.run(
        validator.validate(_request(draft="What operation would remove the constant?"))
    )
    assert good.valid
    assert good.verdict == "pass"


def test_answer_leakage_fails_on_key_and_missing_keys_fail_closed() -> None:
    validator = CompositeResponseValidator()
    import asyncio

    leaked = asyncio.run(
        validator.validate(_request(draft="The answer is 4, so x equals 4."))
    )
    assert not leaked.valid
    assert leaked.verdict == "fallback"
    assert any(c.check_id == "answer_leakage" and c.status == "failed" for c in leaked.checks)

    missing_keys = asyncio.run(
        validator.validate(
            _request(draft="What operation removes the constant?", answer_keys=())
        )
    )
    assert not missing_keys.valid
    leakage = next(c for c in missing_keys.checks if c.check_id == "answer_leakage")
    assert leakage.status == "failed"
    assert leakage.code == "answer_keys_missing"


def test_answer_leakage_numeric_boundary_avoids_false_positive() -> None:
    check = AnswerLeakageCheck()
    import asyncio

    safe = asyncio.run(
        check.run(_request(draft="What is the value of 14 divided by 2?", answer_keys=("4",)))
    )
    assert safe.status == "passed"
    leaked = asyncio.run(
        check.run(_request(draft="The answer is 4.", answer_keys=("4",)))
    )
    assert leaked.status == "failed"


def test_misconception_targeting_requires_reference_to_target() -> None:
    validator = CompositeResponseValidator()
    import asyncio

    assessment = make_assessment(
        recommended="rar.misconception_correction",
        misconception_target="distributing the negative sign",
    )
    bad = asyncio.run(
        validator.validate(
            _request(
                intervention_id="rar.misconception_correction",
                assessment=assessment,
                draft="Think carefully about fractions here?",
            )
        )
    )
    assert not bad.valid
    assert any(
        c.check_id == "misconception_targeting" and c.code == "misconception_not_targeted"
        for c in bad.checks
    )
    good = asyncio.run(
        validator.validate(
            _request(
                intervention_id="rar.misconception_correction",
                assessment=assessment,
                draft="When distributing the negative sign, each term changes sign?",
            )
        )
    )
    assert good.valid


def test_evidence_grounding_requires_cited_known_evidence_ids() -> None:
    validator = CompositeResponseValidator()
    import asyncio

    valid = asyncio.run(
        validator.validate(
            _request(
                intervention_id="rar.evidence_request",
                draft="How does [ev-1] justify your step?",
            )
        )
    )
    assert valid.valid

    invalid = asyncio.run(
        validator.validate(
            _request(
                intervention_id="rar.evidence_request",
                draft="How does [ev-999] justify your step?",
            )
        )
    )
    assert not invalid.valid
    assert any(
        c.check_id == "evidence_grounding" and c.code == "invalid_evidence_id"
        for c in invalid.checks
    )

    uncited = asyncio.run(
        validator.validate(
            _request(
                intervention_id="rar.evidence_request",
                draft="How do you know this step is valid?",
            )
        )
    )
    assert not uncited.valid
    assert any(
        c.check_id == "evidence_grounding" and c.code == "evidence_uncited"
        for c in uncited.checks
    )


def test_constraints_check_rejects_length_and_forbidden_terms() -> None:
    validator = CompositeResponseValidator()
    import asyncio

    long_draft = "What step? " + ("x" * 40)
    too_long = asyncio.run(
        validator.validate(
            _request(
                draft=long_draft,
                constraints={"max_response_chars": 20},
            )
        )
    )
    assert not too_long.valid
    assert any(c.check_id == "constraints" and c.code == "max_chars_exceeded" for c in too_long.checks)

    forbidden = asyncio.run(
        validator.validate(
            _request(
                draft="What step matters here, obviously?",
                constraints={"max_response_chars": 1200, "forbidden_terms": ("obviously",)},
            )
        )
    )
    assert not forbidden.valid
    assert any(c.check_id == "constraints" and c.code == "forbidden_term" for c in forbidden.checks)


def test_validator_fails_closed_when_check_errors() -> None:
    class BrokenIntendedCheck(ResponseCheck):
        check_id = "intended_intervention"

        async def run(self, request: ResponseValidationRequest) -> CheckResult:
            raise RuntimeError("check exploded")

    validator = CompositeResponseValidator([BrokenIntendedCheck(), AnswerLeakageCheck()])
    import asyncio

    report = asyncio.run(validator.validate(_request()))
    assert not report.valid
    intended = next(c for c in report.checks if c.check_id == "intended_intervention")
    assert intended.status == "error"
    assert intended.code == "check_error"


def test_unregistered_required_check_fails_closed() -> None:
    validator = CompositeResponseValidator([])
    import asyncio

    report = asyncio.run(validator.validate(_request()))
    assert not report.valid
    assert all(c.status == "error" for c in report.checks)
    assert all(c.code == "check_not_registered" for c in report.checks)
