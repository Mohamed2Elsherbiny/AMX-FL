"""Consent registry and learner-data governance service."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from amxfl.core.contracts import utcnow
from amxfl.core.errors import ConfigurationError
from amxfl.governance.auth import TokenAuthenticator
from amxfl.governance.models import (
    ConsentRecord,
    DataGovernancePolicy,
    GovernanceAuditEvent,
    GovernanceError,
    Principal,
)


class ConsentRegistry:
    """Async-safe in-memory consent records with explicit revocation/expiry."""

    def __init__(self) -> None:
        self._records: dict[str, ConsentRecord] = {}
        self._lock = asyncio.Lock()

    async def grant(
        self,
        *,
        learner_id: str,
        scopes: Iterable[str] | None = None,
        session_id: str | None = None,
        expires_at: datetime | None = None,
        ttl_seconds: float = 2_592_000.0,
        policy_version: str = "1.0.0",
        now: datetime | None = None,
        consent_id: str | None = None,
    ) -> ConsentRecord:
        clock = now or utcnow()
        expiry = expires_at or (clock + timedelta(seconds=ttl_seconds))
        if expiry <= clock:
            raise ValueError("consent expiry must be in the future")
        scope_tuple = tuple(scopes or ("interaction_processing",))
        if not scope_tuple:
            raise ValueError("consent requires at least one scope")
        kwargs: dict[str, Any] = {
            "learner_id": learner_id,
            "session_id": session_id,
            "scopes": scope_tuple,
            "policy_version": policy_version,
            "granted_at": clock,
            "expires_at": expiry,
        }
        if consent_id is not None:
            kwargs["consent_id"] = consent_id
        record = ConsentRecord(**kwargs)
        async with self._lock:
            self._records[record.consent_id] = record
        return record

    async def register(self, record: ConsentRecord) -> ConsentRecord:
        async with self._lock:
            self._records[record.consent_id] = record
        return record

    async def revoke(
        self, consent_id: str, *, now: datetime | None = None
    ) -> ConsentRecord:
        clock = now or utcnow()
        async with self._lock:
            record = self._records.get(consent_id)
            if record is None:
                raise GovernanceError(
                    "consent_required", "Consent record was not found"
                )
            revoked = record.model_copy(update={"revoked_at": clock})
            self._records[consent_id] = revoked
            return revoked

    async def get(self, consent_id: str) -> ConsentRecord | None:
        async with self._lock:
            record = self._records.get(consent_id)
            return record.model_copy(deep=True) if record is not None else None

    async def validate(
        self,
        *,
        consent_id: str | None,
        learner_id: str,
        session_id: str | None,
        required_scopes: Iterable[str],
        now: datetime | None = None,
    ) -> ConsentRecord:
        if consent_id is None:
            raise GovernanceError(
                "consent_required", "Explicit learner consent is required"
            )
        record = await self.get(consent_id)
        if record is None:
            raise GovernanceError(
                "consent_required", "Consent record was not found"
            )
        clock = now or utcnow()
        if record.learner_id != learner_id:
            raise GovernanceError(
                "authorization_failed",
                "Consent record does not belong to this learner",
            )
        if (
            record.session_id is not None
            and session_id is not None
            and record.session_id != session_id
        ):
            raise GovernanceError(
                "consent_session_mismatch",
                "Consent record is scoped to a different session",
            )
        if record.revoked_at is not None and record.revoked_at <= clock:
            raise GovernanceError(
                "consent_revoked", "Learner consent has been revoked"
            )
        if record.granted_at > clock:
            raise GovernanceError(
                "consent_not_yet_valid", "Learner consent is not yet active"
            )
        if clock >= record.expires_at:
            raise GovernanceError(
                "consent_expired", "Learner consent has expired"
            )
        missing = sorted(set(required_scopes) - set(record.scopes))
        if missing:
            raise GovernanceError(
                "consent_scope_missing",
                f"Consent is missing required scopes: {', '.join(missing)}",
                details={"missing_scopes": missing},
            )
        return record

    async def list_records(self) -> tuple[ConsentRecord, ...]:
        async with self._lock:
            return tuple(
                self._records[key].model_copy(deep=True)
                for key in sorted(self._records)
            )


class LearnerDataGovernor:
    """Fail-closed authorization, consent, redaction, retention, and audit."""

    def __init__(
        self,
        policy: DataGovernancePolicy | None = None,
        *,
        authenticator: TokenAuthenticator | None = None,
        consents: ConsentRegistry | None = None,
    ) -> None:
        self.policy = policy or DataGovernancePolicy()
        self.authenticator = authenticator
        self.consents = consents or ConsentRegistry()
        self._audit: list[GovernanceAuditEvent] = []
        self._audit_lock = asyncio.Lock()

    async def _record_audit(
        self,
        event_type: str,
        *,
        session_id: str | None = None,
        principal_id: str | None = None,
        learner_id: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> GovernanceAuditEvent:
        event = GovernanceAuditEvent(
            type=event_type,  # type: ignore[arg-type]
            session_id=session_id,
            principal_id=principal_id,
            learner_id=learner_id,
            details=dict(details or {}),
        )
        async with self._audit_lock:
            self._audit.append(event)
        return event

    async def get_audit_log(self) -> tuple[GovernanceAuditEvent, ...]:
        async with self._audit_lock:
            return tuple(event.model_copy(deep=True) for event in self._audit)

    async def record_event(
        self,
        event_type: str,
        *,
        session_id: str | None = None,
        principal_id: str | None = None,
        learner_id: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> GovernanceAuditEvent:
        """Append a content-minimized audit event from an adapter."""
        return await self._record_audit(
            event_type,
            session_id=session_id,
            principal_id=principal_id,
            learner_id=learner_id,
            details=details,
        )

    async def authenticate(
        self, token: str | None, *, session_id: str | None = None
    ) -> Principal | None:
        if self.authenticator is None:
            await self._record_audit(
                "auth_denied",
                session_id=session_id,
                details={"reason": "authenticator_not_configured"},
            )
            return None
        principal = self.authenticator.authenticate(token)
        if principal is None:
            await self._record_audit(
                "auth_denied",
                session_id=session_id,
                details={"reason": "invalid_credentials"},
            )
            return None
        await self._record_audit(
            "auth_succeeded",
            session_id=session_id,
            principal_id=principal.principal_id,
        )
        return principal

    async def grant_consent(
        self,
        *,
        learner_id: str,
        scopes: Iterable[str] | None = None,
        session_id: str | None = None,
        expires_at: datetime | None = None,
        ttl_seconds: float | None = None,
        now: datetime | None = None,
    ) -> ConsentRecord:
        record = await self.consents.grant(
            learner_id=learner_id,
            scopes=scopes or self.policy.required_scopes,
            session_id=session_id,
            expires_at=expires_at,
            ttl_seconds=(
                ttl_seconds
                if ttl_seconds is not None
                else self.policy.consent_ttl_seconds
            ),
            policy_version=self.policy.policy_version,
            now=now,
        )
        await self._record_audit(
            "consent_granted",
            session_id=session_id,
            learner_id=learner_id,
            details={
                "consent_id": record.consent_id,
                "scopes": list(record.scopes),
            },
        )
        return record

    async def revoke_consent(
        self, consent_id: str, *, now: datetime | None = None
    ) -> ConsentRecord:
        record = await self.consents.revoke(consent_id, now=now)
        await self._record_audit(
            "consent_revoked",
            session_id=record.session_id,
            learner_id=record.learner_id,
            details={"consent_id": consent_id},
        )
        return record

    async def authorize_access(
        self,
        *,
        principal: Principal | None,
        session_id: str,
        learner_id: str,
        consent_id: str | None,
        required_scopes: Iterable[str] | None = None,
        now: datetime | None = None,
    ) -> ConsentRecord | None:
        """Authorize a learner turn; records content-minimized audit events."""
        if principal is None:
            await self._record_audit(
                "access_denied",
                session_id=session_id,
                learner_id=learner_id,
                details={"reason": "unauthenticated"},
            )
            raise GovernanceError(
                "authentication_failed", "Principal is not authenticated"
            )
        allowed_actor = principal.principal_id == learner_id or principal.has_role(
            "moderator"
        ) or principal.has_role("instructor")
        if not allowed_actor or not (
            principal.has_role("learner")
            or principal.has_role("moderator")
            or principal.has_role("instructor")
        ):
            await self._record_audit(
                "access_denied",
                session_id=session_id,
                principal_id=principal.principal_id,
                learner_id=learner_id,
                details={"reason": "principal_not_authorized"},
            )
            raise GovernanceError(
                "authorization_failed",
                "Principal is not authorized for this learner/session",
            )
        if not self.policy.require_consent:
            await self._record_audit(
                "access_authorized",
                session_id=session_id,
                principal_id=principal.principal_id,
                learner_id=learner_id,
                details={"consent_id": consent_id, "scopes": []},
            )
            return None
        scopes = tuple(required_scopes or self.policy.required_scopes)
        try:
            record = await self.consents.validate(
                consent_id=consent_id,
                learner_id=learner_id,
                session_id=session_id,
                required_scopes=scopes,
                now=now,
            )
        except GovernanceError as exc:
            await self._record_audit(
                "consent_denied",
                session_id=session_id,
                principal_id=principal.principal_id,
                learner_id=learner_id,
                details={
                    "consent_id": consent_id,
                    "reason": exc.reason,
                },
            )
            raise
        await self._record_audit(
            "access_authorized",
            session_id=session_id,
            principal_id=principal.principal_id,
            learner_id=learner_id,
            details={
                "consent_id": record.consent_id,
                "scopes": list(record.scopes),
            },
        )
        return record

    async def authorize_turn(
        self,
        *,
        principal: Principal | None,
        session_id: str,
        learner_id: str,
        consent_id: str | None,
        required_scopes: Iterable[str] | None = None,
        now: datetime | None = None,
    ) -> ConsentRecord | None:
        return await self.authorize_access(
            principal=principal,
            session_id=session_id,
            learner_id=learner_id,
            consent_id=consent_id,
            required_scopes=required_scopes,
            now=now,
        )

    def _sanitize_metadata_with_count(
        self, metadata: Mapping[str, Any] | None
    ) -> tuple[dict[str, Any], int]:
        sensitive = {key.lower() for key in self.policy.sensitive_metadata_keys}
        removed = 0

        def _clean(value: Any) -> Any:
            nonlocal removed
            if isinstance(value, Mapping):
                cleaned: dict[str, Any] = {}
                for key, item in value.items():
                    if str(key).lower() in sensitive:
                        removed += 1
                        continue
                    cleaned[str(key)] = _clean(item)
                return cleaned
            if isinstance(value, (list, tuple)):
                return [_clean(item) for item in value]
            return value

        return _clean(dict(metadata or {})), removed

    def sanitize_metadata(
        self, metadata: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """Recursively remove configured sensitive metadata keys."""
        return self._sanitize_metadata_with_count(metadata)[0]

    async def sanitize_metadata_with_audit(
        self,
        metadata: Mapping[str, Any] | None,
        *,
        session_id: str | None = None,
        learner_id: str | None = None,
    ) -> dict[str, Any]:
        raw = dict(metadata or {})
        cleaned, removed = self._sanitize_metadata_with_count(raw)
        if removed:
            await self._record_audit(
                "redaction_applied",
                session_id=session_id,
                learner_id=learner_id,
                details={"removed_key_count": removed},
            )
        return cleaned

    async def export_learner_data(
        self, store: Any, *, session_id: str, learner_id: str
    ) -> dict[str, Any]:
        session = await store.get_session(session_id)
        learner = await store.get_learner(session_id, learner_id)
        group = await store.get_group(session_id)
        export = {
            "schema_version": "1.0.0",
            "session_id": session_id,
            "learner_id": learner_id,
            "session": session.model_dump(mode="json"),
            "learner": learner.model_dump(mode="json") if learner is not None else None,
            "group": group.model_dump(mode="json") if group is not None else None,
        }
        await self._record_audit(
            "data_exported",
            session_id=session_id,
            learner_id=learner_id,
        )
        return export

    async def erase_learner_data(
        self, store: Any, *, session_id: str, learner_id: str
    ) -> bool:
        erase = getattr(store, "erase_learner", None)
        if erase is None:
            raise ConfigurationError(
                "Session store does not support learner erasure"
            )
        erased = bool(await erase(session_id, learner_id))
        await self._record_audit(
            "data_erased",
            session_id=session_id,
            learner_id=learner_id,
            details={"erased": erased},
        )
        return erased

    async def purge_expired(
        self, store: Any, *, now: datetime | None = None
    ) -> dict[str, Any]:
        list_sessions = getattr(store, "list_sessions", None)
        delete_session = getattr(store, "delete_session", None)
        if list_sessions is None or delete_session is None:
            raise ConfigurationError(
                "Session store does not support retention purge"
            )
        clock = now or utcnow()
        cutoff = clock - timedelta(seconds=self.policy.retention_seconds)
        sessions = sorted(
            await list_sessions(), key=lambda session: session.session_id
        )
        purged: list[str] = []
        for session in sessions:
            if session.updated_at <= cutoff:
                if await delete_session(session.session_id):
                    purged.append(session.session_id)
                    await self._record_audit(
                        "retention_purged",
                        session_id=session.session_id,
                        details={"retention_seconds": self.policy.retention_seconds},
                    )
        return {
            "purged_count": len(purged),
            "purged_session_ids": purged,
            "cutoff": cutoff.isoformat(),
            "policy_version": self.policy.policy_version,
        }
