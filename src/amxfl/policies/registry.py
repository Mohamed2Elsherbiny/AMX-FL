"""Immutable policy version registry with explicit promotion and rollback.

Promotion is an offline/controlled operation: a candidate artifact must carry an
evaluation report that recommends promotion, and the caller must supply an approval.
Runtime evaluation never mutates the registry.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from amxfl.observability.tracing import canonical_hash
from amxfl.policies.layered import (
    LayeredPolicy,
    PolicyCandidate,
    PolicyPromotionError,
    PolicyRegistryError,
    PolicyVersionRecord,
)


def version_key(version: str) -> tuple[tuple[int, object], ...]:
    """Deterministic version ordering supporting numeric and lexical segments."""
    key: list[tuple[int, object]] = []
    for part in version.split("."):
        try:
            key.append((0, int(part)))
        except ValueError:
            key.append((1, part))
    return tuple(key)


class PolicyRegistry:
    """Immutable versioned policy store with one active version per policy id."""

    def __init__(
        self,
        policies: Iterable[LayeredPolicy] = (),
        *,
        active: Mapping[str, str] | None = None,
    ) -> None:
        self._policies: dict[str, dict[str, LayeredPolicy]] = {}
        self._active: dict[str, str] = {}
        self._history: dict[str, list[PolicyVersionRecord]] = {}
        for policy in policies:
            self.register(policy)
        if active is not None:
            for policy_id, version in active.items():
                self._require_version(policy_id, version)
                self._active[policy_id] = version
        for policy_id, versions in self._policies.items():
            if policy_id not in self._active:
                self._active[policy_id] = max(versions, key=version_key)

    # -- registration and lookup -------------------------------------------------

    def register(self, policy: LayeredPolicy) -> LayeredPolicy:
        """Register a new immutable version; duplicate versions are rejected."""
        versions = self._policies.setdefault(policy.policy_id, {})
        if policy.version in versions:
            raise PolicyRegistryError(
                f"Policy {policy.policy_id!r} version {policy.version!r} is already registered",
                details={"policy_id": policy.policy_id, "version": policy.version},
            )
        versions[policy.version] = policy
        self._history.setdefault(policy.policy_id, [])
        if policy.policy_id not in self._active:
            self._active[policy.policy_id] = policy.version
        return policy

    def _require_version(self, policy_id: str, version: str) -> LayeredPolicy:
        try:
            return self._policies[policy_id][version]
        except KeyError as exc:
            raise PolicyRegistryError(
                f"Unknown policy {policy_id!r} version {version!r}",
                details={"policy_id": policy_id, "version": version},
            ) from exc

    def get(self, policy_id: str, version: str | None = None) -> LayeredPolicy:
        """Resolve an exact version, or the active version when ``version`` is None."""
        if policy_id not in self._policies:
            raise PolicyRegistryError(
                f"Unknown policy id {policy_id!r}",
                details={"policy_id": policy_id},
            )
        resolved = version if version is not None else self._active[policy_id]
        return self._require_version(policy_id, resolved)

    def try_get(self, policy_id: str, version: str | None = None) -> LayeredPolicy | None:
        try:
            return self.get(policy_id, version)
        except PolicyRegistryError:
            return None

    def active_version(self, policy_id: str) -> str:
        if policy_id not in self._active:
            raise PolicyRegistryError(
                f"Unknown policy id {policy_id!r}",
                details={"policy_id": policy_id},
            )
        return self._active[policy_id]

    def active(self, policy_id: str) -> LayeredPolicy:
        return self.get(policy_id, self.active_version(policy_id))

    def policy_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._policies))

    def versions(self, policy_id: str) -> tuple[str, ...]:
        if policy_id not in self._policies:
            raise PolicyRegistryError(
                f"Unknown policy id {policy_id!r}",
                details={"policy_id": policy_id},
            )
        return tuple(sorted(self._policies[policy_id], key=version_key))

    def history(self, policy_id: str) -> tuple[PolicyVersionRecord, ...]:
        if policy_id not in self._policies:
            raise PolicyRegistryError(
                f"Unknown policy id {policy_id!r}",
                details={"policy_id": policy_id},
            )
        return tuple(self._history.get(policy_id, ()))

    # -- adaptation lifecycle ----------------------------------------------------

    def promote(
        self,
        candidate: PolicyCandidate,
        *,
        approval_id: str,
        approved_by: str,
    ) -> LayeredPolicy:
        """Promote a reviewed candidate to a new immutable active version."""
        if not approval_id.strip():
            raise PolicyPromotionError("Promotion requires a non-empty approval_id")
        if not approved_by.strip():
            raise PolicyPromotionError("Promotion requires a non-empty approved_by")
        report = candidate.evaluation_report
        if report.recommendation != "promote":
            raise PolicyPromotionError(
                "Candidate evaluation report does not recommend promotion",
                details={"candidate_id": candidate.candidate_id},
            )
        if report.candidate_hash != candidate.artifact_hash:
            raise PolicyPromotionError(
                "Candidate evaluation report hash does not match the artifact",
                details={"candidate_id": candidate.candidate_id},
            )
        existing = self._policies.get(candidate.policy_id, {})
        if candidate.target_version in existing:
            raise PolicyPromotionError(
                f"Target version {candidate.target_version!r} already exists and is immutable",
                details={"policy_id": candidate.policy_id},
            )
        from_version = self._active.get(candidate.policy_id)
        if from_version is not None and version_key(candidate.target_version) <= version_key(
            from_version
        ):
            raise PolicyPromotionError(
                "Promoted version must be greater than the active version; use rollback",
                details={
                    "policy_id": candidate.policy_id,
                    "from_version": from_version,
                    "to_version": candidate.target_version,
                },
            )
        policy = candidate.to_policy()
        self.register(policy)
        self._active[policy.policy_id] = policy.version
        self._history[policy.policy_id].append(
            PolicyVersionRecord(
                operation="promote",
                policy_id=policy.policy_id,
                from_version=from_version,
                to_version=policy.version,
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.artifact_hash,
                evaluation_report_hash=canonical_hash(report.model_dump(mode="json")),
                approval_id=approval_id,
                approved_by=approved_by,
                diff_hash=canonical_hash(candidate.diff),
            )
        )
        return policy

    def rollback(
        self,
        policy_id: str,
        version: str,
        *,
        approval_id: str,
        approved_by: str,
    ) -> LayeredPolicy:
        """Select a prior approved version as active without deleting history."""
        if not approval_id.strip():
            raise PolicyPromotionError("Rollback requires a non-empty approval_id")
        if not approved_by.strip():
            raise PolicyPromotionError("Rollback requires a non-empty approved_by")
        target = self._require_version(policy_id, version)
        current = self._active[policy_id]
        if version == current:
            raise PolicyPromotionError(
                f"Policy {policy_id!r} version {version!r} is already active",
                details={"policy_id": policy_id},
            )
        if version_key(version) > version_key(current):
            raise PolicyPromotionError(
                "Rollback must target an earlier approved version",
                details={
                    "policy_id": policy_id,
                    "active_version": current,
                    "target_version": version,
                },
            )
        self._active[policy_id] = version
        self._history[policy_id].append(
            PolicyVersionRecord(
                operation="rollback",
                policy_id=policy_id,
                from_version=current,
                to_version=version,
                approval_id=approval_id,
                approved_by=approved_by,
            )
        )
        return target


__all__ = ["PolicyRegistry", "version_key"]
