"""Bounded retry/repair/fallback planning for explicit failure recovery."""
from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field

from amxfl.core.contracts import AgentError, StrictModel
from amxfl.core.errors import FailureCode
from amxfl.policies.interventions import InterventionDefinition


class RecoveryAction(StrEnum):
    RETRY = "retry"
    REPAIR = "repair"
    FALLBACK = "fallback"
    ABORT = "abort"


class RecoveryDecision(StrictModel):
    action: Literal["retry", "repair", "fallback", "abort"]
    reason: str
    next_intervention_id: str | None = None
    delay_ms: int = Field(default=0, ge=0)


class RecoveryPolicy(StrictModel):
    """Deterministic failure policy; configured and versioned by engine config."""

    policy_version: str = "1.0.0"
    max_attempts: int = Field(default=2, ge=1, le=10)
    base_delay_ms: int = Field(default=0, ge=0, le=60_000)
    max_delay_ms: int = Field(default=10_000, ge=0, le=120_000)

    def _delay(self, attempt: int) -> int:
        if self.base_delay_ms == 0:
            return 0
        return min(self.base_delay_ms * (2 ** max(0, attempt - 1)), self.max_delay_ms)

    def _fallback_or_abort(
        self,
        reason: str,
        intervention: InterventionDefinition | None,
        *,
        attempt: int,
    ) -> RecoveryDecision:
        if intervention is not None and intervention.fallback_intervention_id:
            return RecoveryDecision(
                action="fallback",
                reason=f"{reason}; selecting fallback intervention",
                next_intervention_id=intervention.fallback_intervention_id,
            )
        return RecoveryDecision(
            action="abort",
            reason=f"{reason}; no fallback available",
            delay_ms=self._delay(attempt),
        )

    def plan(
        self,
        failure: AgentError,
        *,
        attempt: int,
        intervention: InterventionDefinition | None = None,
        verdict: str | None = None,
    ) -> RecoveryDecision:
        code = failure.code
        non_retryable_abort = {
            FailureCode.PROVIDER_AUTH_FAILED.value,
            FailureCode.PROVIDER_CONFIGURATION.value,
            FailureCode.DEADLINE_EXCEEDED.value,
        }
        if code in non_retryable_abort:
            return RecoveryDecision(action="abort", reason=f"Non-retryable failure: {code}")

        if code == FailureCode.POLICY_DENIED.value:
            return self._fallback_or_abort("Policy denied intervention", intervention, attempt=attempt)

        if code in {
            FailureCode.RESPONSE_VALIDATION_FAILED.value,
            FailureCode.AGENT_SCHEMA_INVALID.value,
        }:
            if verdict == "fallback":
                return self._fallback_or_abort("Response validation failed", intervention, attempt=attempt)
            if attempt < self.max_attempts:
                action = (
                    "repair"
                    if code == FailureCode.AGENT_SCHEMA_INVALID.value
                    else "retry"
                )
                return RecoveryDecision(
                    action=action,  # type: ignore[arg-type]
                    reason=f"Retrying after {code}",
                    delay_ms=self._delay(attempt),
                )
            return self._fallback_or_abort("Recovery attempts exhausted", intervention, attempt=attempt)

        if failure.retryable and attempt < self.max_attempts:
            return RecoveryDecision(
                action="retry",
                reason=f"Retryable failure: {code}",
                delay_ms=self._delay(attempt),
            )
        if code in {
            FailureCode.PROVIDER_TIMEOUT.value,
            FailureCode.PROVIDER_RATE_LIMITED.value,
            FailureCode.AGENT_TIMEOUT.value,
            FailureCode.AGENT_ERROR.value,
            FailureCode.AGENT_SCHEMA_INVALID.value,
            FailureCode.RESPONSE_VALIDATION_FAILED.value,
        }:
            return self._fallback_or_abort(f"Failure {code}", intervention, attempt=attempt)
        return RecoveryDecision(action="abort", reason=f"Unrecoverable failure: {code}")
