from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from amxfl.core.contracts import InteractionTurn, Provenance, StateValue
from amxfl.core.errors import ConfigurationError
from amxfl.core.state import GroupState, LearnerState, SessionState
from amxfl.core.store import InMemorySessionStore
from amxfl.governance import (
    ConsentRegistry,
    DataGovernancePolicy,
    GovernanceError,
    LearnerDataGovernor,
    Principal,
    TokenAuthenticator,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _provenance() -> Provenance:
    return Provenance(kind="observed", source="test", method="unit")


def _authenticator() -> TokenAuthenticator:
    return TokenAuthenticator.from_tokens(
        {
            "learner-token": Principal(principal_id="alice", roles=("learner",)),
            "tutor-token": Principal(principal_id="bob", roles=("learner",)),
            "mod-token": Principal(principal_id="mod1", roles=("moderator",)),
            "instructor-token": Principal(
                principal_id="inst1", roles=("instructor",)
            ),
            "admin-token": Principal(principal_id="admin1", roles=("admin",)),
        }
    )


def _governor(**policy_kwargs: object) -> LearnerDataGovernor:
    return LearnerDataGovernor(
        DataGovernancePolicy(**policy_kwargs),
        authenticator=_authenticator(),
    )


def test_token_authenticator_hashes_and_never_exposes_tokens() -> None:
    authenticator = _authenticator()
    assert repr(authenticator) == "TokenAuthenticator(entries=5)"
    text = repr(authenticator)
    for token in (
        "learner-token",
        "tutor-token",
        "mod-token",
        "instructor-token",
        "admin-token",
    ):
        assert token not in text
    principal = authenticator.authenticate("learner-token")
    assert principal is not None
    assert principal.principal_id == "alice"
    assert principal.roles == ("learner",)
    assert authenticator.authenticate("wrong") is None
    assert authenticator.authenticate(None) is None
    assert authenticator.authenticate("") is None


@pytest.mark.asyncio
async def test_consent_registry_validation_revocation_and_expiry() -> None:
    registry = ConsentRegistry()
    record = await registry.grant(
        learner_id="alice",
        session_id="s1",
        scopes=("interaction_processing", "evaluation"),
        expires_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    assert record.is_active_at(NOW) is True
    assert await registry.get(record.consent_id) == record
    assert await registry.list_records() == (record,)

    validated = await registry.validate(
        consent_id=record.consent_id,
        learner_id="alice",
        session_id="s1",
        required_scopes=("interaction_processing",),
        now=NOW + timedelta(minutes=5),
    )
    assert validated.consent_id == record.consent_id

    async def reason(**kwargs: object) -> str:
        with pytest.raises(GovernanceError) as exc:
            await registry.validate(
                consent_id=kwargs.pop("consent_id", record.consent_id),
                learner_id=kwargs.pop("learner_id", "alice"),
                session_id=kwargs.pop("session_id", "s1"),
                required_scopes=kwargs.pop(
                    "required_scopes", ("interaction_processing",)
                ),
                now=kwargs.pop("now", NOW),
            )
        return exc.value.reason

    assert await reason(consent_id=None) == "consent_required"
    assert await reason(consent_id="missing") == "consent_required"
    assert await reason(learner_id="bob") == "authorization_failed"
    assert await reason(session_id="s2") == "consent_session_mismatch"
    assert await reason(required_scopes=("withheld_scope",)) == "consent_scope_missing"
    assert await reason(now=NOW + timedelta(hours=2)) == "consent_expired"
    assert await reason(now=NOW - timedelta(seconds=1)) == "consent_not_yet_valid"

    revoked = await registry.revoke(record.consent_id, now=NOW)
    assert revoked.revoked_at == NOW
    assert await reason(now=NOW) == "consent_revoked"

    with pytest.raises(GovernanceError) as missing:
        await registry.revoke("missing")
    assert missing.value.reason == "consent_required"
    with pytest.raises(ValueError):
        await registry.grant(
            learner_id="alice", expires_at=NOW, now=NOW
        )


@pytest.mark.asyncio
async def test_governor_authentication_authorization_and_audit() -> None:
    governor = _governor()
    assert await governor.authenticate("bad-token", session_id="s1") is None
    principal = await governor.authenticate("learner-token", session_id="s1")
    assert principal is not None
    assert principal.principal_id == "alice"

    consent = await governor.grant_consent(
        learner_id="alice", session_id="s1", now=NOW
    )
    authorized = await governor.authorize_access(
        principal=principal,
        session_id="s1",
        learner_id="alice",
        consent_id=consent.consent_id,
        now=NOW,
    )
    assert authorized is not None
    assert authorized.consent_id == consent.consent_id

    moderator = Principal(principal_id="mod1", roles=("moderator",))
    assert (
        await governor.authorize_access(
            principal=moderator,
            session_id="s1",
            learner_id="alice",
            consent_id=consent.consent_id,
            now=NOW,
        )
        is not None
    )

    other = Principal(principal_id="bob", roles=("learner",))
    weird = Principal(principal_id="admin1", roles=("admin",))
    with pytest.raises(GovernanceError) as exc:
        await governor.authorize_access(
            principal=None,
            session_id="s1",
            learner_id="alice",
            consent_id=consent.consent_id,
            now=NOW,
        )
    assert exc.value.reason == "authentication_failed"
    with pytest.raises(GovernanceError) as exc:
        await governor.authorize_access(
            principal=other,
            session_id="s1",
            learner_id="alice",
            consent_id=consent.consent_id,
            now=NOW,
        )
    assert exc.value.reason == "authorization_failed"
    with pytest.raises(GovernanceError) as exc:
        await governor.authorize_access(
            principal=weird,
            session_id="s1",
            learner_id="alice",
            consent_id=consent.consent_id,
            now=NOW,
        )
    assert exc.value.reason == "authorization_failed"
    with pytest.raises(GovernanceError) as exc:
        await governor.authorize_access(
            principal=principal,
            session_id="s1",
            learner_id="alice",
            consent_id=consent.consent_id,
            now=NOW + timedelta(days=60),
        )
    assert exc.value.reason == "consent_expired"

    await governor.revoke_consent(consent.consent_id, now=NOW)
    with pytest.raises(GovernanceError) as exc:
        await governor.authorize_access(
            principal=principal,
            session_id="s1",
            learner_id="alice",
            consent_id=consent.consent_id,
            now=NOW,
        )
    assert exc.value.reason == "consent_revoked"

    audit = await governor.get_audit_log()
    event_types = [event.type for event in audit]
    assert "auth_denied" in event_types
    assert "auth_succeeded" in event_types
    assert "consent_granted" in event_types
    assert "consent_revoked" in event_types
    assert "access_authorized" in event_types
    assert "access_denied" in event_types
    dumped = " ".join(event.model_dump_json() for event in audit)
    assert "learner-token" not in dumped
    assert "bad-token" not in dumped
    assert "mod-token" not in dumped


@pytest.mark.asyncio
async def test_governor_without_consent_requirement() -> None:
    governor = _governor(require_consent=False)
    principal = Principal(principal_id="alice", roles=("learner",))
    result = await governor.authorize_access(
        principal=principal,
        session_id="s1",
        learner_id="alice",
        consent_id=None,
        now=NOW,
    )
    assert result is None
    with pytest.raises(GovernanceError):
        await governor.authorize_access(
            principal=None,
            session_id="s1",
            learner_id="alice",
            consent_id=None,
            now=NOW,
        )


@pytest.mark.asyncio
async def test_metadata_redaction_removes_sensitive_keys_recursively() -> None:
    governor = _governor()
    metadata = {
        "Email": "learner@example.test",
        "visible": "ok",
        "nested": {
            "api_key": "sk-secret",
            "authorization": "Bearer secret",
            "keep": 7,
            "list": [{"phone": "12345", "ok": True}, "plain"],
        },
    }
    cleaned = governor.sanitize_metadata(metadata)
    assert cleaned == {
        "visible": "ok",
        "nested": {"keep": 7, "list": [{"ok": True}, "plain"]},
    }
    dumped = repr(cleaned)
    assert "learner@example.test" not in dumped
    assert "sk-secret" not in dumped
    assert "Bearer secret" not in dumped
    assert "12345" not in dumped

    audited = await governor.sanitize_metadata_with_audit(
        metadata, session_id="s1", learner_id="alice"
    )
    assert audited == cleaned
    audit = await governor.get_audit_log()
    assert [event.type for event in audit] == ["redaction_applied"]
    assert audit[0].details == {"removed_key_count": 4}
    audit_dump = " ".join(event.model_dump_json() for event in audit)
    assert "learner@example.test" not in audit_dump
    assert "sk-secret" not in audit_dump

    await governor.sanitize_metadata_with_audit(
        {"visible": "ok"}, session_id="s1", learner_id="alice"
    )
    assert len(await governor.get_audit_log()) == 1


@pytest.mark.asyncio
async def test_export_and_erase_learner_data() -> None:
    store = InMemorySessionStore()
    alice_turn = InteractionTurn(
        speaker_id="alice", role="learner", text="my private reasoning"
    )
    tutor_turn = InteractionTurn(speaker_id="tutor", role="tutor", text="hint")
    bob_turn = InteractionTurn(speaker_id="bob", role="learner", text="other turn")
    await store.create_session(
        SessionState(
            session_id="s1",
            environment="immersive_vr",
            learning_objective="Solve equations",
            activity="discussion",
            participant_ids=("alice", "bob"),
            interaction_history=(alice_turn, tutor_turn, bob_turn),
        )
    )
    await store.save_learner(
        LearnerState(
            learner_id="alice",
            session_id="s1",
            observed_uncertainty=(
                StateValue(value="unsure", provenance=_provenance()),
            ),
            observed_response_count=1,
        )
    )
    await store.save_group(
        GroupState(
            group_id="g1",
            session_id="s1",
            participant_ids=("alice", "bob"),
            participation_distribution=(
                StateValue(
                    value={"alice": 0.6, "bob": 0.4}, provenance=_provenance()
                ),
            ),
        )
    )

    governor = _governor()
    export = await governor.export_learner_data(
        store, session_id="s1", learner_id="alice"
    )
    assert export["schema_version"] == "1.0.0"
    assert export["learner_id"] == "alice"
    assert export["learner"]["observed_response_count"] == 1
    assert [turn["text"] for turn in export["session"]["interaction_history"]] == [
        "my private reasoning",
        "hint",
        "other turn",
    ]
    assert export["group"]["participant_ids"] == ["alice", "bob"]

    assert (
        await governor.erase_learner_data(
            store, session_id="s1", learner_id="alice"
        )
        is True
    )
    assert (
        await governor.erase_learner_data(
            store, session_id="s1", learner_id="alice"
        )
        is False
    )
    session = await store.get_session("s1")
    assert session.participant_ids == ("bob",)
    assert [turn.text for turn in session.interaction_history] == [
        "hint",
        "other turn",
    ]
    assert await store.get_learner("s1", "alice") is None
    group = await store.get_group("s1")
    assert group is not None
    assert group.participant_ids == ("bob",)
    assert group.participation_distribution[0].value == {"bob": 0.4}
    assert "my private reasoning" not in session.model_dump_json()

    audit = await governor.get_audit_log()
    assert [event.type for event in audit] == [
        "data_exported",
        "data_erased",
        "data_erased",
    ]
    with pytest.raises(ConfigurationError):
        await governor.erase_learner_data(object(), session_id="s1", learner_id="bob")
    with pytest.raises(ConfigurationError):
        await governor.purge_expired(object(), now=NOW)


@pytest.mark.asyncio
async def test_retention_purge_deletes_only_expired_sessions() -> None:
    store = InMemorySessionStore()
    await store.create_session(
        SessionState(
            session_id="s-old",
            environment="vr",
            learning_objective="Old",
            activity="discussion",
            updated_at=NOW - timedelta(seconds=200),
        )
    )
    await store.create_session(
        SessionState(
            session_id="s-new",
            environment="vr",
            learning_objective="New",
            activity="discussion",
            updated_at=NOW - timedelta(seconds=10),
        )
    )
    await store.save_learner(
        LearnerState(learner_id="a", session_id="s-old")
    )
    governor = _governor(retention_seconds=100.0)
    report = await governor.purge_expired(store, now=NOW)
    assert report["purged_count"] == 1
    assert report["purged_session_ids"] == ["s-old"]
    assert report["policy_version"] == "1.0.0"
    assert [session.session_id for session in await store.list_sessions()] == [
        "s-new"
    ]
    assert await store.get_learner("s-old", "a") is None
    again = await governor.purge_expired(store, now=NOW)
    assert again["purged_count"] == 0
    audit = await governor.get_audit_log()
    assert [event.type for event in audit] == ["retention_purged"]
    assert audit[0].session_id == "s-old"
