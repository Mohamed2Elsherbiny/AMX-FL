"""Shared contract suite executed by all v3 environment adapters."""
from __future__ import annotations

from typing import Any

from amxfl.governance.service import LearnerDataGovernor


async def run_environment_adapter_contract(
    *,
    adapter: Any,
    governor: LearnerDataGovernor,
    expected_response: str | None = "What operation would remove the constant term?",
    expected_response_prefix: str | None = None,
) -> None:
    """Assert the common fail-closed adapter boundary behavior.

    The suite uses only the public adapter ``handle`` method and governance service.
    It never imports transport-specific or domain-specific types, so WebXR and the
    non-WebXR structured-event adapter run exactly the same contract checks.
    """
    secret = "super-secret-token"

    # Invalid schema fails closed and never echoes credential-shaped input.
    invalid = await adapter.handle(
        "conn-x", {"type": "bogus", "token": secret}
    )
    assert invalid.type == "error"
    assert invalid.error is not None
    assert invalid.error.code == "invalid_message"
    assert secret not in invalid.model_dump_json()

    # Authentication failure is explicit and leaves no connection behind.
    denied = await adapter.handle(
        "conn-x",
        {
            "type": "join",
            "session_id": "sess-a",
            "learner_id": "alice",
            "token": "wrong-token",
            "learning_objective": "Solve 2x + 3 = 11",
        },
    )
    assert denied.type == "error"
    assert denied.error is not None
    assert denied.error.code == "authentication_failed"
    assert secret not in denied.model_dump_json()
    assert "wrong-token" not in denied.model_dump_json()

    # Consent is required before any session join is authorized.
    no_consent = await adapter.handle(
        "conn-x",
        {
            "type": "join",
            "session_id": "sess-a",
            "learner_id": "alice",
            "token": "alice-token",
            "learning_objective": "Solve 2x + 3 = 11",
        },
    )
    assert no_consent.type == "error"
    assert no_consent.error is not None
    assert no_consent.error.code == "consent_required"
    assert adapter.connection_count == 0

    # A new session requires a learning objective even when consent exists.
    await governor.grant_consent(learner_id="alice", session_id="sess-new")
    missing_objective = await adapter.handle(
        "conn-x",
        {
            "type": "join",
            "session_id": "sess-new",
            "learner_id": "alice",
            "token": "alice-token",
            "consent_id": (
                await governor.grant_consent(
                    learner_id="alice", session_id="sess-new"
                )
            ).consent_id,
        },
    )
    assert missing_objective.type == "error"
    assert missing_objective.error is not None
    assert missing_objective.error.code == "invalid_message"

    # Chat before join fails closed; ping is safe when disconnected.
    not_connected = await adapter.handle(
        "conn-x", {"type": "chat", "text": "hello"}
    )
    assert not_connected.type == "error"
    assert not_connected.error is not None
    assert not_connected.error.code == "not_connected"
    loose_ping = await adapter.handle("conn-x", {"type": "ping"})
    assert loose_ping.type == "pong"
    assert loose_ping.session_id is None

    consent = await governor.grant_consent(
        learner_id="alice", session_id="sess-a"
    )
    joined = await adapter.handle(
        "conn-a",
        {
            "type": "join",
            "session_id": "sess-a",
            "learner_id": "alice",
            "token": "alice-token",
            "consent_id": consent.consent_id,
            "learning_objective": "Solve 2x + 3 = 11",
            "participant_ids": ["alice", "bob"],
        },
    )
    assert joined.type == "joined"
    assert joined.adapter_id
    assert joined.adapter_version
    assert joined.connection_id == "conn-a"
    assert joined.session_id == "sess-a"
    assert joined.learner_id == "alice"
    assert joined.status == "joined"
    assert joined.reconnected is False
    assert joined.learning_objective == "Solve 2x + 3 = 11"
    assert joined.participant_ids == ("alice", "bob")
    assert joined.turn_count == 0
    assert joined.error is None
    assert "alice-token" not in joined.model_dump_json()
    assert adapter.connection_count == 1

    # Reconnect is idempotent and reported explicitly.
    reconnected = await adapter.handle(
        "conn-a",
        {
            "type": "join",
            "session_id": "sess-a",
            "learner_id": "alice",
            "token": "alice-token",
            "consent_id": consent.consent_id,
            "learning_objective": "Solve 2x + 3 = 11",
            "participant_ids": ["alice", "bob"],
        },
    )
    assert reconnected.type == "joined"
    assert reconnected.session_id == "sess-a"
    assert adapter.connection_count == 1

    pong = await adapter.handle("conn-a", {"type": "ping"})
    assert pong.type == "pong"
    assert pong.session_id == "sess-a"
    assert pong.learner_id == "alice"

    # Session and learner identity mismatches are rejected fail-closed.
    wrong_session = await adapter.handle(
        "conn-a", {"type": "chat", "session_id": "other", "text": "hello"}
    )
    assert wrong_session.type == "error"
    assert wrong_session.error is not None
    assert wrong_session.error.code == "authorization_failed"
    wrong_learner = await adapter.handle(
        "conn-a", {"type": "chat", "learner_id": "bob", "text": "hello"}
    )
    assert wrong_learner.type == "error"
    assert wrong_learner.error is not None
    assert wrong_learner.error.code == "authorization_failed"
    empty_chat = await adapter.handle("conn-a", {"type": "chat", "text": "   "})
    assert empty_chat.type == "error"
    assert empty_chat.error is not None
    assert empty_chat.error.code == "invalid_message"

    # Approved chat response is translated without leaking credentials or metadata.
    response = await adapter.handle(
        "conn-a",
        {
            "type": "chat",
            "text": "Can you just give me the answer?",
            "answer_keys": ["4"],
            "metadata": {
                "topic": "linear_equations",
                "email": "learner@example.test",
                "nested": {"api_key": "sk-secret", "keep": 3},
            },
        },
    )
    assert response.type == "response"
    assert response.status == "delivered"
    assert response.session_id == "sess-a"
    assert response.learner_id == "alice"
    assert response.response_text
    if expected_response is not None:
        assert response.response_text == expected_response
    if expected_response_prefix is not None:
        assert response.response_text.startswith(expected_response_prefix)
    assert response.intervention_id == "rar.reflective_questioning"
    assert response.validation_report_id is not None
    assert response.turn_id is not None
    assert response.trace_id is not None
    assert response.error is None
    response_dump = response.model_dump_json()
    for forbidden in (
        "alice-token",
        "sk-secret",
        "learner@example.test",
        "Can you just give me the answer?",
    ):
        assert forbidden not in response_dump

    # Leave clears connection state; subsequent chat is rejected.
    left = await adapter.handle("conn-a", {"type": "leave"})
    assert left.type == "left"
    assert left.session_id == "sess-a"
    assert left.learner_id == "alice"
    assert adapter.connection_count == 0
    after_leave = await adapter.handle(
        "conn-a", {"type": "chat", "text": "still there?"}
    )
    assert after_leave.type == "error"
    assert after_leave.error is not None
    assert after_leave.error.code == "not_connected"

    # Governance audit contains lifecycle evidence but no secret/raw content.
    audit = await governor.get_audit_log()
    event_types = {event.type for event in audit}
    assert {
        "auth_denied",
        "auth_succeeded",
        "consent_granted",
        "access_authorized",
        "session_joined",
        "session_left",
        "connection_rejected",
    } <= event_types
    audit_dump = " ".join(event.model_dump_json() for event in audit)
    for forbidden in (
        "alice-token",
        "wrong-token",
        secret,
        "learner@example.test",
        "sk-secret",
        "Can you just give me the answer?",
    ):
        assert forbidden not in audit_dump
