"""Exception hierarchy and failure codes for AMX-FL."""
from __future__ import annotations

from enum import StrEnum
from typing import Any


class FailureCode(StrEnum):
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RATE_LIMITED = "provider_rate_limited"
    PROVIDER_AUTH_FAILED = "provider_auth_failed"
    PROVIDER_MALFORMED = "provider_malformed"
    PROVIDER_CONFIGURATION = "provider_configuration"
    AGENT_TIMEOUT = "agent_timeout"
    AGENT_SCHEMA_INVALID = "agent_schema_invalid"
    AGENT_ERROR = "agent_error"
    POLICY_DENIED = "policy_denied"
    RESPONSE_VALIDATION_FAILED = "response_validation_failed"
    RETRIEVAL_FAILED = "retrieval_failed"
    DEADLINE_EXCEEDED = "deadline_exceeded"


class AMXFLError(Exception):
    """Base error carrying a stable machine-readable code and details."""

    code: str = "amxfl_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})

    def __str__(self) -> str:
        return self.message


class ConfigurationError(AMXFLError):
    code = "configuration_error"


class DuplicateAgentError(AMXFLError):
    code = "duplicate_agent"


class AgentNotFoundError(AMXFLError):
    code = "agent_not_found"


class RoleResolutionError(AMXFLError):
    code = "role_resolution_error"


class StateStoreError(AMXFLError):
    code = "state_store_error"


class StateNotFoundError(StateStoreError):
    code = "state_not_found"
