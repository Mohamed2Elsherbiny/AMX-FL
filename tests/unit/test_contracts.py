from __future__ import annotations

import pytest
from pydantic import ValidationError

from amxfl.core.contracts import (
    AgentError,
    AgentRequest,
    AgentResponse,
    EvidenceItem,
    StateValue,
    StrictModel,
)
from amxfl.core.state import Provenance


class _Sample(StrictModel):
    name: str


def test_strict_model_rejects_extra_fields_and_is_frozen() -> None:
    with pytest.raises(ValidationError):
        _Sample(name="x", unexpected=1)
    item = _Sample(name="x")
    with pytest.raises(ValidationError):
        item.name = "y"  # type: ignore[misc]


def test_state_value_preserves_observed_vs_inferred_provenance() -> None:
    observed = StateValue[str](
        value="I am not sure",
        provenance=Provenance(kind="observed", source="turn:1"),
    )
    inferred = StateValue[str](
        value="uncertain_about_step_2",
        provenance=Provenance(
            kind="inferred", source="agent:evaluator", method="heuristic", confidence=0.6
        ),
    )
    assert observed.provenance.kind == "observed"
    assert inferred.provenance.kind == "inferred"
    assert inferred.provenance.confidence == 0.6
    with pytest.raises(ValidationError):
        Provenance(kind="guess", source="x")


def test_evidence_item_bounds_relevance() -> None:
    with pytest.raises(ValidationError):
        EvidenceItem(
            evidence_id="e1",
            content="x",
            source_id="s1",
            source_type="learning_material",
            relevance_score=1.5,
        )


def test_agent_response_requires_consistent_error() -> None:
    base = dict(
        request_id="req_1",
        agent_id="a",
        agent_version="1.0.0",
        latency_ms=1.0,
        trace_id="tr_1",
    )
    with pytest.raises(ValidationError):
        AgentResponse(status="error", **base)
    with pytest.raises(ValidationError):
        AgentResponse(
            status="ok",
            error=AgentError(code="x", message="y"),
            **base,
        )
    ok = AgentResponse(status="ok", output={"a": 1}, **base)
    assert ok.status == "ok"
    err = AgentResponse(
        status="error",
        error=AgentError(code="x", message="y", retryable=True),
        **base,
    )
    assert err.error is not None and err.error.retryable


def test_agent_request_round_trip() -> None:
    req = AgentRequest(
        session_id="s1",
        turn_id="t1",
        task="situation_assessment",
        payload={"message": "help"},
        trace_id="tr1",
    )
    dumped = req.model_dump(mode="json")
    assert AgentRequest.model_validate(dumped) == req
