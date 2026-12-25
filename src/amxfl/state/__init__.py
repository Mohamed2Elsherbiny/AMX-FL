"""Versioned scoped state manager, storage ports, and read views for AMX-FL 3.0."""
from amxfl.state.errors import (
    StateCommitError,
    StateConsistencyError,
    StateError,
    StateRebuildError,
    StateRevisionConflictError,
    StateScopeError,
)
from amxfl.state.manager import StateCommitHooks, StateManager
from amxfl.state.memory import (
    ContentStore,
    InMemoryContentStore,
    InMemorySnapshotStore,
    SnapshotStore,
)
from amxfl.state.models import (
    STATE_SCOPES,
    CommitResult,
    StateEnvelope,
    StateProposal,
    StateScope,
)
from amxfl.state.views import (
    ContextEntry,
    ContextExclusion,
    ContextUnavailableError,
    ScopedContext,
    ScopedContextBuilder,
    ScopeRevisionRef,
    StateContextAssembler,
)

__all__ = [
    "STATE_SCOPES",
    "CommitResult",
    "ContentStore",
    "ContextEntry",
    "ContextExclusion",
    "ContextUnavailableError",
    "InMemoryContentStore",
    "InMemorySnapshotStore",
    "ScopeRevisionRef",
    "ScopedContext",
    "ScopedContextBuilder",
    "SnapshotStore",
    "StateCommitError",
    "StateCommitHooks",
    "StateConsistencyError",
    "StateContextAssembler",
    "StateEnvelope",
    "StateError",
    "StateManager",
    "StateProposal",
    "StateRebuildError",
    "StateRevisionConflictError",
    "StateScope",
    "StateScopeError",
]
