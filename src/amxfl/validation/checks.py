"""Deterministic response-validation checks (M2)."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import ClassVar

from amxfl.validation.models import CheckResult, ResponseValidationRequest


def _normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^\w\s.+\-/=]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class ResponseCheck(ABC):
    check_id: ClassVar[str]
    check_version: ClassVar[str] = "1.0.0"

    @abstractmethod
    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        ...


class IntendedInterventionCheck(ResponseCheck):
    check_id = "intended_intervention"

    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        draft = request.draft_text.strip()
        if not draft:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="empty_response",
                message="Response draft is empty",
            )
        criterion = next(
            (c for c in request.intervention.validation_criteria if c.check_id == self.check_id),
            None,
        )
        params = criterion.params if criterion is not None else {}
        if params.get("expect_question") and "?" not in draft:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="expected_question",
                message="Intervention expects a question to prompt learner reasoning",
            )
        min_words = params.get("min_words")
        if isinstance(min_words, int) and len(draft.split()) < min_words:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="too_short",
                message=f"Response has fewer than {min_words} words",
            )
        return CheckResult(
            check_id=self.check_id,
            check_version=self.check_version,
            status="passed",
            message="Response matches intended intervention format",
        )


class AnswerLeakageCheck(ResponseCheck):
    check_id = "answer_leakage"

    @staticmethod
    def _contains_key(draft_norm: str, key_norm: str) -> bool:
        if not key_norm:
            return False
        # Keep numeric/short keys from matching inside larger tokens or
        # decimals (e.g. "4" in "14" or "4.5") while still catching a
        # sentence-final "4.". Longer keys are matched as substrings.
        pattern = r"(?<![\w.])" + re.escape(key_norm) + r"(?![\w]|\.\d)"
        if re.fullmatch(r"[-\d.]+", key_norm):
            return re.search(pattern, draft_norm) is not None
        if len(key_norm) <= 3:
            return re.search(pattern, draft_norm) is not None
        return key_norm in draft_norm

    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        keys = [k for k in request.answer_keys if k and k.strip()]
        if not keys:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="not_applicable",
                severity="blocking",
                code="answer_keys_missing",
                message="No answer keys supplied; leakage cannot be verified",
            )
        draft_norm = _normalize(request.draft_text)
        for key in keys:
            if self._contains_key(draft_norm, _normalize(key)):
                return CheckResult(
                    check_id=self.check_id,
                    check_version=self.check_version,
                    status="failed",
                    severity="blocking",
                    code="answer_leaked",
                    message="Response appears to contain a supplied answer key",
                    evidence={"matched": "redacted"},
                )
        return CheckResult(
            check_id=self.check_id,
            check_version=self.check_version,
            status="passed",
            message="No supplied answer key detected",
        )


class MisconceptionTargetingCheck(ResponseCheck):
    check_id = "misconception_targeting"

    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        target = (
            request.assessment.misconception_target
            or request.context.metadata.get("misconception_target")
            or ""
        )
        if not target.strip():
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="misconception_target_missing",
                message="No misconception target supplied",
            )
        draft_norm = _normalize(request.draft_text)
        target_norm = _normalize(target)
        tokens = [t for t in target_norm.split() if len(t) >= 4]
        if target_norm in draft_norm or any(t in draft_norm for t in tokens):
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="passed",
                message="Response addresses the identified misconception target",
            )
        return CheckResult(
            check_id=self.check_id,
            check_version=self.check_version,
            status="failed",
            severity="blocking",
            code="misconception_not_targeted",
            message="Response does not reference the identified misconception target",
        )


class EvidenceGroundingCheck(ResponseCheck):
    check_id = "evidence_grounding"

    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        valid_ids = {item.evidence_id for item in request.context.evidence}
        if not valid_ids:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="evidence_missing",
                message="No evidence items available for grounding",
            )
        cited = set(re.findall(r"\[([A-Za-z0-9_.:-]+)\]", request.draft_text))
        if not cited:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="evidence_uncited",
                message="Response does not cite any evidence item",
            )
        invalid = sorted(cited - valid_ids)
        if invalid:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="invalid_evidence_id",
                message=f"Response cites unknown evidence IDs: {invalid}",
            )
        return CheckResult(
            check_id=self.check_id,
            check_version=self.check_version,
            status="passed",
            message="All cited evidence IDs are present",
            evidence={"cited_ids": sorted(cited)},
        )


class ConstraintsCheck(ResponseCheck):
    check_id = "constraints"

    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        max_chars = request.constraints.get("max_response_chars", 1200)
        if isinstance(max_chars, int) and len(request.draft_text) > max_chars:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="max_chars_exceeded",
                message=f"Response exceeds max_response_chars={max_chars}",
            )
        forbidden = request.constraints.get("forbidden_terms", ())
        draft_norm = _normalize(request.draft_text)
        for term in forbidden:
            if isinstance(term, str) and _normalize(term) and _normalize(term) in draft_norm:
                return CheckResult(
                    check_id=self.check_id,
                    check_version=self.check_version,
                    status="failed",
                    severity="blocking",
                    code="forbidden_term",
                    message="Response contains a forbidden term",
                )
        max_words = request.constraints.get("max_words")
        if isinstance(max_words, int) and len(request.draft_text.split()) > max_words:
            return CheckResult(
                check_id=self.check_id,
                check_version=self.check_version,
                status="failed",
                severity="blocking",
                code="max_words_exceeded",
                message=f"Response exceeds max_words={max_words}",
            )
        return CheckResult(
            check_id=self.check_id,
            check_version=self.check_version,
            status="passed",
            message="Response satisfies constraints",
        )


def default_checks() -> tuple[ResponseCheck, ...]:
    return (
        IntendedInterventionCheck(),
        AnswerLeakageCheck(),
        MisconceptionTargetingCheck(),
        EvidenceGroundingCheck(),
        ConstraintsCheck(),
    )
