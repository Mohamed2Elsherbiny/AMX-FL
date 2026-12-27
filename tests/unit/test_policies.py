from __future__ import annotations

import copy
from pathlib import Path

import pytest
from pydantic import ValidationError

from amxfl.core.state import SessionState
from amxfl.policies.engine import PolicyEngine
from amxfl.policies.interventions import (
    CatalogValidationError,
    load_catalog_dict,
    load_catalog_yaml,
    load_default_catalog,
)
from amxfl.policies.models import PolicyContext, SituationAssessment
from tests.helpers import make_assessment

GOLDEN_RAR_V1_HASH = "661779a5ebdbd71655a8e48b468da98a9017f9387720587aa1d694a75a7718c5"


def _session() -> SessionState:
    return SessionState(
        session_id="s1",
        environment="collaborative",
        learning_objective="Solve 2x + 3 = 11",
        activity="discussion",
        participant_ids=("student_01", "student_02"),
    )


def _context(
    assessment: SituationAssessment | None = None,
    *,
    evidence: tuple = (),
    constraints: dict | None = None,
) -> PolicyContext:
    return PolicyContext(
        trace_id="tr1",
        session=_session(),
        assessment=assessment or make_assessment(),
        evidence=evidence,
        answer_keys=("4",),
        constraints=constraints or {},
    )


def test_default_catalog_has_expected_entries_and_golden_hash() -> None:
    registry = load_default_catalog()
    assert registry.taxonomy_id == "rar"
    assert registry.taxonomy_version == "1.0.0"
    assert len(registry.entries()) == 8
    assert registry.config_hash == GOLDEN_RAR_V1_HASH
    ids = {entry.intervention_id for entry in registry.entries()}
    assert ids == {
        "rar.reflective_questioning",
        "rar.conceptual_hint",
        "rar.guided_explanation",
        "rar.misconception_correction",
        "rar.evidence_request",
        "rar.peer_engagement",
        "rar.conflict_mediation",
        "rar.consolidation",
    }
    assert registry.fallback_chain("rar.reflective_questioning") == (
        "rar.conceptual_hint",
        "rar.guided_explanation",
    )


def test_catalog_rejects_duplicates_unknown_checks_and_fallback_cycles() -> None:
    catalog_path = (
        Path(__file__).resolve().parents[2]
        / "src/amxfl/policies/catalog/rar_v1.yaml"
    )
    raw = load_catalog_yaml(catalog_path)
    assert raw.taxonomy_version == "1.0.0"
    import yaml

    base = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))

    duplicate = copy.deepcopy(base)
    duplicate["entries"].append(copy.deepcopy(duplicate["entries"][0]))
    with pytest.raises(CatalogValidationError):
        load_catalog_dict(duplicate)

    unknown_check = copy.deepcopy(base)
    unknown_check["entries"][0]["validation_criteria"][0]["check_id"] = "made_up_check"
    with pytest.raises(CatalogValidationError):
        load_catalog_dict(unknown_check)

    unknown_fallback = copy.deepcopy(base)
    unknown_fallback["entries"][0]["fallback_intervention_id"] = "rar.missing"
    with pytest.raises(CatalogValidationError):
        load_catalog_dict(unknown_fallback)

    cycle = copy.deepcopy(base)
    cycle["entries"][0]["fallback_intervention_id"] = "rar.conceptual_hint"
    cycle["entries"][1]["fallback_intervention_id"] = "rar.reflective_questioning"
    with pytest.raises(CatalogValidationError):
        load_catalog_dict(cycle)


def test_policy_allows_valid_intervention_and_sets_constraints() -> None:
    engine = PolicyEngine(load_default_catalog())
    decision = engine.evaluate(_context())
    assert decision.decision == "allow"
    assert decision.intervention_id == "rar.reflective_questioning"
    assert decision.intervention_version == "1.0.0"
    assert decision.constraints["forbid_answer_leakage"] is True
    assert "preconditions" in decision.selected_rule_ids
    assert all(outcome.passed for outcome in decision.outcomes)
    assert "preconditions" in engine.rule_ids()
    resolved = engine.resolve_intervention(decision)
    assert resolved is not None
    assert resolved.intervention_id == "rar.reflective_questioning"


def test_policy_no_intervention_path() -> None:
    engine = PolicyEngine(load_default_catalog())
    decision = engine.evaluate(_context(make_assessment(required=False)))
    assert decision.decision == "no_intervention"
    assert decision.intervention_id is None
    assert decision.outcomes[0].code == "no_intervention"


def test_policy_denies_missing_precondition_and_missing_evidence() -> None:
    engine = PolicyEngine(load_default_catalog())
    missing_misconception = make_assessment(
        recommended="rar.misconception_correction",
        misconception_target=None,
    )
    denied = engine.evaluate(_context(missing_misconception))
    assert denied.decision == "deny"
    assert denied.intervention_id == "rar.misconception_correction"
    assert any(
        not outcome.passed and outcome.code == "precondition_failed"
        for outcome in denied.outcomes
    )

    evidence_required = make_assessment(recommended="rar.evidence_request")
    denied_evidence = engine.evaluate(_context(evidence_required, evidence=()))
    assert denied_evidence.decision == "deny"
    assert any(outcome.code == "evidence_required" for outcome in denied_evidence.outcomes)


def test_policy_evaluation_is_deterministic_and_context_is_frozen() -> None:
    engine = PolicyEngine(load_default_catalog())
    context = _context()
    first = engine.evaluate(context)
    second = engine.evaluate(context)
    assert first.decision == second.decision
    assert first.intervention_id == second.intervention_id
    assert first.selected_rule_ids == second.selected_rule_ids
    assert [o.model_dump() for o in first.outcomes] == [o.model_dump() for o in second.outcomes]
    with pytest.raises(ValidationError):
        context.trace_id = "different"  # type: ignore[misc]

    extra = {
        "trace_id": "t",
        "session": _session(),
        "assessment": make_assessment(),
        "unexpected": 1,
    }
    with pytest.raises(ValidationError):
        PolicyContext.model_validate(extra)
