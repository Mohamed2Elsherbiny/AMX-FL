"""Typed errors for the v3 state manager and consistency checks."""
from __future__ import annotations

from amxfl.core.errors import AMXFLError


class StateError(AMXFLError):
    """Base error for v3 state operations."""

    code = "state_error"


class StateRevisionConflictError(StateError):
    """Raised when a proposal's expected_revision does not match the snapshot."""

    code = "state_revision_conflict"


class StateScopeError(StateError):
    """Raised when a state write targets an undeclared scope."""

    code = "state_scope_violation"


class StateCommitError(StateError):
    """Raised when a snapshot+journal commit cannot complete atomically."""

    code = "state_commit_failed"


class StateRebuildError(StateError):
    """Raised when a snapshot cannot be reconstructed from checkpoint+journal."""

    code = "state_rebuild_failed"


class StateConsistencyError(StateError):
    """Raised when rebuilt snapshots do not match authoritative snapshots."""

    code = "state_consistency_failed"
