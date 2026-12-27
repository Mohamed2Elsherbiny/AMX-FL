from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from amxfl import AMXFL
from amxfl.core.contracts import utcnow
from amxfl.core.errors import ConfigurationError
from amxfl.core.registry import AgentRegistry
from amxfl.governance import (
    DataGovernancePolicy,
    GovernanceError,
    LearnerDataGovernor,
    Principal,
    TokenAuthenticator,
)
from amxfl.integration import WebXRGateway, WebXRMessage
from tests.helpers import make_agents, make_assessment


def _framework_and_gateway():
    moderator, tutor = make_agents(
        moderator_default=make_assessment(),
        tutor_default={
            "response_text": "What operation would remove the constant term?"
        },
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    governor = LearnerDataGovernor(
        DataGovernancePolicy(),
        authenticator=TokenAuthenticator.from_tokens(
            {
                "alice-token": Principal(principal_id="alice", roles=("learner",)),
                "bob-token": Principal(principal_id="bob", roles=("learner",)),
                "mod-token": Principal(principal_id="mod1", roles=("moderator",)),
            }
        ),
    )
    framework = AMXFL(registry=registry, governor=governor)
    gateway = WebXRGateway(framework)
    return framework, gateway, governor, moderator, tutor


async def _join(
    gateway: WebXRGateway,
    governor: LearnerDataGovernor,
    *,
    connection_id: str,
    learner_id: str,
    token: str,
    session_id: str,
    learning_objective: str = "Solve 2x + 3 = 11",
    participant_ids: tuple[str, ...] = (),
    consent_ttl: float = 3600.0,
    consent_session: str | None = None,
):
    consent = await governor.grant_consent(
        learner_id=learner_id,
        session_id=consent_session or session_id,
        ttl_seconds=consent_ttl,
    )
    outbound = await gateway.handle(
        connection_id,
        {
            "type": "join",
            "session_id": session_id,
            "learner_id": learner_id,
            "token": token,
            "consent_id": consent.consent_id,
            "learning_objective": learning_objective,
            "participant_ids": list(participant_ids),
        },
    )
    return consent, outbound


@pytest.mark.asyncio
async def test_webxr_requires_governor() -> None:
    with pytest.raises(ConfigurationError):
        WebXRGateway(AMXFL())


@pytest.mark.asyncio
async def test_webxr_join_auth_consent_redaction_chat_and_leave() -> None:
    framework, gateway, governor, _, _ = _framework_and_gateway()

    denied = await gateway.handle(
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
    assert gateway.connection_count == 0

    bad_schema = await gateway.handle(
        "conn-x",
        {"type": "bogus", "token": "super-secret-token"},
    )
    assert bad_schema.type == "error"
    assert bad_schema.error is not None
    assert bad_schema.error.code == "invalid_message"
    assert "super-secret-token" not in bad_schema.model_dump_json()

    no_consent = await gateway.handle(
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
    assert gateway.connection_count == 0

    missing_objective = await gateway.handle(
        "conn-x",
        {
            "type": "join",
            "session_id": "sess-new",
            "learner_id": "alice",
            "token": "alice-token",
            "consent_id": (await governor.grant_consent(
                learner_id="alice", session_id="sess-new"
            )).consent_id,
        },
    )
    assert missing_objective.error is not None
    assert missing_objective.error.code == "invalid_message"

    consent, joined = await _join(
        gateway,
        governor,
        connection_id="conn-a",
        learner_id="alice",
        token="alice-token",
        session_id="sess-a",
        participant_ids=("alice", "bob"),
    )
    assert joined.type == "joined"
    assert joined.session_id == "sess-a"
    assert joined.learner_id == "alice"
    assert joined.status == "joined"
    assert joined.reconnected is False
    assert joined.learning_objective == "Solve 2x + 3 = 11"
    assert joined.participant_ids == ("alice", "bob")
    assert joined.turn_count == 0
    assert gateway.connection_count == 1
    assert "alice-token" not in joined.model_dump_json()

    pong = await gateway.handle("conn-a", {"type": "ping"})
    assert pong.type == "pong"
    assert pong.session_id == "sess-a"
    assert pong.learner_id == "alice"

    response = await gateway.handle(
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
    assert response.response_text == "What operation would remove the constant term?"
    assert response.intervention_id == "rar.reflective_questioning"
    assert response.validation_report_id is not None
    assert response.turn_id is not None
    assert response.trace_id is not None
    assert response.error is None
    dumped = response.model_dump_json()
    assert "alice-token" not in dumped
    assert "sk-secret" not in dumped

    session = await framework.store.get_session("sess-a")
    assert [turn.role for turn in session.interaction_history] == ["learner", "tutor"]
    assert session.interaction_history[0].metadata == {
        "topic": "linear_equations",
        "nested": {"keep": 3},
    }

    audit = await governor.get_audit_log()
    audit_types = [event.type for event in audit]
    assert "auth_denied" in audit_types
    assert "auth_succeeded" in audit_types
    assert "consent_granted" in audit_types
    assert "session_joined" in audit_types
    assert "access_authorized" in audit_types
    assert "redaction_applied" in audit_types
    audit_dump = " ".join(event.model_dump_json() for event in audit)
    for secret in (
        "alice-token",
        "wrong-token",
        "super-secret-token",
        "learner@example.test",
        "sk-secret",
        "Can you just give me the answer?",
    ):
        assert secret not in audit_dump

    left = await gateway.handle("conn-a", {"type": "leave"})
    assert left.type == "left"
    assert left.status == "left"
    assert gateway.connection_count == 0
    not_connected = await gateway.handle(
        "conn-a", {"type": "chat", "text": "hello again"}
    )
    assert not_connected.error is not None
    assert not_connected.error.code == "not_connected"
    second_leave = await gateway.handle("conn-a", {"type": "leave"})
    assert second_leave.error is not None
    assert second_leave.error.code == "not_connected"


@pytest.mark.asyncio
async def test_chat_validation_errors_and_removed_mismatch() -> None:
    framework, gateway, governor, moderator, _ = _framework_and_gateway()
    consent, joined = await _join(
        gateway,
        governor,
        connection_id="conn-a",
        learner_id="alice",
        token="alice-token",
        session_id="sess-a",
    )
    assert joined.type == "joined"
    assert consent.consent_id

    calls_before = len(moderator.calls)
    empty = await gateway.handle("conn-a", {"type": "chat", "text": "   "})
    assert empty.type == "error"
    assert empty.error is not None
    assert empty.error.code == "invalid_message"
    wrong_session = await gateway.handle(
        "conn-a", {"type": "chat", "session_id": "sess-b", "text": "hello"}
    )
    assert wrong_session.error is not None
    assert wrong_session.error.code == "authorization_failed"
    wrong_learner = await gateway.handle(
        "conn-a", {"type": "chat", "learner_id": "bob", "text": "hello"}
    )
    assert wrong_learner.error is not None
    assert wrong_learner.error.code == "authorization_failed"
    assert len(moderator.calls) == calls_before

    await governor.revoke_consent(consent.consent_id)
    revoked = await gateway.handle("conn-a", {"type": "chat", "text": "hello"})
    assert revoked.type == "error"
    assert revoked.error is not None
    assert revoked.error.code == "consent_revoked"
    assert len(moderator.calls) == calls_before

    # An already-expired consent fails closed at join.
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    expired_consent = await governor.grant_consent(
        learner_id="alice",
        session_id="sess-expired",
        ttl_seconds=3600,
        now=past,
    )
    expired = await gateway.handle(
        "conn-exp",
        {
            "type": "join",
            "session_id": "sess-expired",
            "learner_id": "alice",
            "token": "alice-token",
            "consent_id": expired_consent.consent_id,
            "learning_objective": "Solve 2x + 3 = 11",
        },
    )
    assert expired.type == "error"
    assert expired.error is not None
    assert expired.error.code == "consent_expired"

    # A consent that expires while connected also fails on the next chat.
    short_consent = await governor.grant_consent(
        learner_id="alice",
        session_id="sess-short",
        expires_at=datetime.now(timezone.utc) + timedelta(milliseconds=80),
    )
    short_join = await gateway.handle(
        "conn-short",
        {
            "type": "join",
            "session_id": "sess-short",
            "learner_id": "alice",
            "token": "alice-token",
            "consent_id": short_consent.consent_id,
            "learning_objective": "Solve 2x + 3 = 11",
        },
    )
    assert short_join.type == "joined"
    await asyncio.sleep(0.12)
    expired_chat = await gateway.handle(
        "conn-short", {"type": "chat", "text": "hello", "answer_keys": ["4"]}
    )
    assert expired_chat.type == "error"
    assert expired_chat.error is not None
    assert expired_chat.error.code == "consent_expired"
    assert len(moderator.calls) == calls_before


@pytest.mark.asyncio
async def test_reconnect_preserves_session_and_concurrent_sessions_are_isolated() -> None:
    framework, gateway, governor, _, _ = _framework_and_gateway()
    await _join(
        gateway,
        governor,
        connection_id="conn-a1",
        learner_id="alice",
        token="alice-token",
        session_id="sess-a",
        participant_ids=("alice", "bob"),
    )
    await _join(
        gateway,
        governor,
        connection_id="conn-b1",
        learner_id="bob",
        token="bob-token",
        session_id="sess-b",
        participant_ids=("bob",),
    )
    first_a = await gateway.handle(
        "conn-a1",
        {"type": "chat", "text": "Alice first question", "answer_keys": ["4"]},
    )
    first_b = await gateway.handle(
        "conn-b1",
        {"type": "chat", "text": "Bob first question", "answer_keys": ["4"]},
    )
    assert first_a.status == "delivered"
    assert first_b.status == "delivered"

    await gateway.handle("conn-a1", {"type": "leave"})
    reconnected, joined_again = await _join(
        gateway,
        governor,
        connection_id="conn-a2",
        learner_id="alice",
        token="alice-token",
        session_id="sess-a",
        consent_session=None,
    )
    assert reconnected is not None
    assert joined_again.type == "joined"
    assert joined_again.reconnected is True
    assert joined_again.turn_count == 2
    assert joined_again.participant_ids == ("alice", "bob")

    results = await asyncio.gather(
        gateway.handle(
            "conn-a2",
            {"type": "chat", "text": "Alice concurrent turn", "answer_keys": ["4"]},
        ),
        gateway.handle(
            "conn-b1",
            {"type": "chat", "text": "Bob concurrent turn", "answer_keys": ["4"]},
        ),
    )
    assert [result.connection_id for result in results] == ["conn-a2", "conn-b1"]
    assert [result.session_id for result in results] == ["sess-a", "sess-b"]
    assert [result.learner_id for result in results] == ["alice", "bob"]
    assert all(result.status == "delivered" for result in results)
    assert results[0].response_text == "What operation would remove the constant term?"

    session_a = await framework.store.get_session("sess-a")
    session_b = await framework.store.get_session("sess-b")
    assert len(session_a.interaction_history) == 4
    assert len(session_b.interaction_history) == 4
    texts_a = [turn.text for turn in session_a.interaction_history]
    texts_b = [turn.text for turn in session_b.interaction_history]
    assert "Alice first question" in texts_a
    assert "Alice concurrent turn" in texts_a
    assert "Bob first question" not in texts_a
    assert "Bob first question" in texts_b
    assert "Alice first question" not in texts_b
    assert "Alice concurrent turn" not in texts_b
    assert gateway.connection_count == 2


@pytest.mark.asyncio
async def test_concurrent_join_same_session_is_serialized_and_nonparticipant_denied() -> None:
    framework, gateway, governor, _, _ = _framework_and_gateway()
    consent_a = await governor.grant_consent(
        learner_id="alice", session_id="sess-c"
    )
    alice_message = {
        "type": "join",
        "session_id": "sess-c",
        "learner_id": "alice",
        "token": "alice-token",
        "consent_id": consent_a.consent_id,
        "learning_objective": "Solve 3x = 9",
        "participant_ids": ["alice"],
    }
    first, second = await asyncio.gather(
        gateway.handle("conn-1", alice_message),
        gateway.handle("conn-2", alice_message),
    )
    assert first.type == "joined"
    assert second.type == "joined"
    assert sorted([first.reconnected, second.reconnected]) == [False, True]
    assert gateway.connection_count == 2
    assert len(await framework.store.list_sessions()) == 1

    consent_b = await governor.grant_consent(
        learner_id="bob", session_id="sess-c"
    )
    denied = await gateway.handle(
        "conn-b",
        {
            "type": "join",
            "session_id": "sess-c",
            "learner_id": "bob",
            "token": "bob-token",
            "consent_id": consent_b.consent_id,
        },
    )
    assert denied.type == "error"
    assert denied.error is not None
    assert denied.error.code == "authorization_failed"
    assert gateway.connection_count == 2


@pytest.mark.asyncio
async def test_gateway_purge_and_erase_disconnect_connections() -> None:
    framework, gateway, governor, _, _ = _framework_and_gateway()
    await _join(
        gateway,
        governor,
        connection_id="conn-a",
        learner_id="alice",
        token="alice-token",
        session_id="sess-purge",
        participant_ids=("alice", "bob"),
    )
    result = await gateway.handle(
        "conn-a",
        {"type": "chat", "text": "First question", "answer_keys": ["4"]},
    )
    assert result.status == "delivered"
    purged = await gateway.purge_expired(now=utcnow() + timedelta(days=31))
    assert purged["purged_session_ids"] == ["sess-purge"]
    assert gateway.connection_count == 0
    after_purge = await gateway.handle(
        "conn-a", {"type": "chat", "text": "After purge"}
    )
    assert after_purge.error is not None
    assert after_purge.error.code == "not_connected"

    await _join(
        gateway,
        governor,
        connection_id="conn-b",
        learner_id="alice",
        token="alice-token",
        session_id="sess-erase",
        participant_ids=("alice", "bob"),
    )
    erased_chat = await gateway.handle(
        "conn-b",
        {"type": "chat", "text": "My private question", "answer_keys": ["4"]},
    )
    assert erased_chat.status == "delivered"
    erased = await gateway.erase_learner(session_id="sess-erase", learner_id="alice")
    assert erased is True
    assert gateway.connection_count == 0
    assert await framework.store.get_learner("sess-erase", "alice") is None
    session = await framework.store.get_session("sess-erase")
    assert session.participant_ids == ("bob",)
    assert all(
        not (turn.speaker_id == "alice" and turn.role == "learner")
        for turn in session.interaction_history
    )
    audit_types = [event.type for event in await governor.get_audit_log()]
    assert "retention_purged" in audit_types
    assert "data_erased" in audit_types


@pytest.mark.asyncio
async def test_framework_session_process_enforces_governance_and_redacts() -> None:
    framework, _, governor, _, _ = _framework_and_gateway()
    consent = await governor.grant_consent(learner_id="alice", session_id="sess-gov")
    session = await framework.create_session(
        learning_objective="Solve 2x + 3 = 11",
        environment="immersive_vr",
        participant_ids=("alice", "bob"),
        session_id="sess-gov",
    )
    with pytest.raises(GovernanceError) as exc:
        await session.process(
            learner_id="alice",
            message="Can you give me the answer?",
        )
    assert exc.value.reason == "authentication_failed"
    before = await framework.store.get_session("sess-gov")
    assert before.interaction_history == ()

    principal = Principal(principal_id="alice", roles=("learner",))
    result = await session.process(
        learner_id="alice",
        message="Can you give me the answer?",
        answer_keys=("4",),
        metadata={"email": "alice@example.test", "safe": "yes"},
        principal=principal,
        consent_id=consent.consent_id,
    )
    assert result.status == "delivered"
    stored = await framework.store.get_session("sess-gov")
    assert stored.interaction_history[0].metadata == {"safe": "yes"}
    assert "alice@example.test" not in stored.model_dump_json()
    audit_types = [event.type for event in await governor.get_audit_log()]
    assert "access_denied" in audit_types
    assert "access_authorized" in audit_types
    assert "redaction_applied" in audit_types

    moderator_principal = Principal(principal_id="mod1", roles=("moderator",))
    result_mod = await session.process(
        learner_id="alice",
        message="Can you give me the answer?",
        answer_keys=("4",),
        principal=moderator_principal,
        consent_id=consent.consent_id,
    )
    assert result_mod.status == "delivered"


@pytest.mark.asyncio
async def test_webxr_message_repr_hides_token_field() -> None:
    message = WebXRMessage(type="join", token="hidden-secret-token")
    assert "hidden-secret-token" not in repr(message)
    assert "token" not in message.model_fields_set - {"token"}
    assert "token" in message.model_fields_set
