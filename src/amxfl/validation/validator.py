"""Composite response validator with fail-closed behavior."""
from __future__ import annotations

from collections.abc import Sequence

from amxfl.validation.checks import ResponseCheck, default_checks
from amxfl.validation.models import (
    CheckResult,
    ResponseValidationReport,
    ResponseValidationRequest,
)

FALLBACK_TRIGGER_CHECKS = frozenset(
    {"answer_leakage", "misconception_targeting", "evidence_grounding"}
)


class CompositeResponseValidator:
    """Runs the checks required by the selected intervention's catalog entry."""

    validator_version = "1.0.0"

    def __init__(self, checks: Sequence[ResponseCheck] | None = None) -> None:
        self._checks: dict[str, ResponseCheck] = {
            check.check_id: check for check in (checks if checks is not None else default_checks())
        }

    def register(self, check: ResponseCheck) -> None:
        self._checks[check.check_id] = check

    async def validate(self, request: ResponseValidationRequest) -> ResponseValidationReport:
        results: list[CheckResult] = []
        for criterion in request.intervention.validation_criteria:
            check = self._checks.get(criterion.check_id)
            if check is None:
                result = CheckResult(
                    check_id=criterion.check_id,
                    check_version="unknown",
                    status="error",
                    severity="blocking",
                    code="check_not_registered",
                    message=f"No response check registered for {criterion.check_id!r}",
                )
            else:
                try:
                    result = await check.run(request)
                except Exception as exc:  # fail closed; never treat errors as pass
                    result = CheckResult(
                        check_id=criterion.check_id,
                        check_version=check.check_version,
                        status="error",
                        severity="blocking",
                        code="check_error",
                        message=f"{type(exc).__name__}: {exc}",
                    )
            if not criterion.required and result.status == "failed":
                result = result.model_copy(update={"severity": "warning"})
            # Required checks must explicitly pass; not_applicable is not a pass.
            if criterion.required and result.status == "not_applicable":
                result = result.model_copy(
                    update={
                        "status": "failed",
                        "severity": "blocking",
                        "code": result.code or "required_check_not_applicable",
                        "message": result.message,
                    }
                )
            results.append(result)

        blocking_failures = [
            r
            for r in results
            if r.severity == "blocking" and r.status in ("failed", "error")
        ]
        valid = not blocking_failures
        if valid:
            verdict = "pass"
        else:
            failed_ids = {r.check_id for r in results if r.status == "failed"}
            if failed_ids & FALLBACK_TRIGGER_CHECKS:
                verdict = "fallback"
            else:
                verdict = "retry"
        return ResponseValidationReport(
            valid=valid,
            verdict=verdict,  # type: ignore[arg-type]
            checks=tuple(results),
            validator_version=self.validator_version,
        )
