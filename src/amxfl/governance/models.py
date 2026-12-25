"""Typed governance models: principals, consent, policy, audit records."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import StrictModel, new_id, utcnow


class Principal(StrictModel):
    """Authenticated transport principal; contains no credential material."""

    principal_id: str = Field(min_length=1)
    roles: tuple[str, ...] = ("learner",)

    def has_role(self, role: str) -> bool:
        return role in self.roles


class ConsentRecord(StrictModel):
    """Explicit learner consent for scoped processing/retention."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    consent_id: str = Field(default_factory=lambda: new_id("consent"))
    learner_id: str = Field(min_length=1)
    session_id: str | None = None
    scopes: tuple[str, ...] = ("interaction_processing",)
    policy_version: str = "1.0.0"
    granted_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    revoked_at: datetime | None = None

    def is_active_at(self, now: datetime) -> bool:
        return (
            self.revoked_at is None
            and self.granted_at <= now
            and now < self.expires_at
        )


class DataGovernancePolicy(StrictModel):
    """Fail-closed learner-data governance configuration."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_version: str = "1.0.0"
    required_scopes: tuple[str, ...] = ("interaction_processing",)
    require_consent: bool = True
    retention_seconds: float = Field(default=2_592_000.0, gt=0.0)  # 30 days
    consent_ttl_seconds: float = Field(default=2_592_000.0, gt=0.0)
    sensitive_metadata_keys: tuple[str, ...] = (
        "email",
        "phone",
        "address",
        "api_key",
        "apikey",
        "token",
        "authorization",
        "password",
        "secret",
    )


class GovernanceAuditEvent(StrictModel):
    """Content-minimized governance audit record (never stores text or tokens)."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    event_id: str = Field(default_factory=lambda: new_id("audit"))
    type: Literal[
        "auth_succeeded",
        "auth_denied",
        "consent_granted",
        "consent_revoked",
        "consent_denied",
        "access_authorized",
        "access_denied",
        "data_exported",
        "data_erased",
        "retention_purged",
        "redaction_applied",
        "session_joined",
        "session_left",
        "connection_rejected",
    ]
    session_id: str | None = None
    principal_id: str | None = None
    learner_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utcnow)


class GovernanceError(Exception):
    """Explicit fail-closed governance denial with a stable reason code."""

    def __init__(
        self,
        reason: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.code = reason
        self.message = message
        self.details = dict(details or {})

    def __str__(self) -> str:
        return self.message
