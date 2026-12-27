"""Scoped, immutable read views and live context assembly for v3."""
from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from pydantic import Field

from amxfl.core.contracts import StrictModel, new_id
from amxfl.observability.tracing import canonical_hash
from amxfl.state.errors import StateError
from amxfl.state.models import STATE_SCOPES, StateEnvelope, StateScope

if TYPE_CHECKING:
    from amxfl.coordination.contracts import TaskContract


class ContextUnavailableError(StateError):
    """Raised when required task context cannot be assembled fail-closed."""

    code = "context_unavailable"


class ContextEntry(StrictModel):
    """One value visible in a task-scoped context view."""

    scope: str = Field(min_length=1)
    key: str = Field(min_length=1)
    value: Any


class ScopeRevisionRef(StrictModel):
    """Revision reference for a state scope included in a context view."""

    scope: str = Field(min_length=1)
    scope_id: str = Field(min_length=1)
    revision: int = Field(ge=0)


class ContextExclusion(StrictModel):
    """A scope or field omitted from a context view with its reason."""

    scope: str = Field(min_length=1)
    key: str | None = None
    reason: str = Field(min_length=1)


def _context_hash(context: ScopedContext) -> str:
    payload = context.model_dump(mode="json")
    payload.pop("view_id", None)
    payload.pop("assembly_hash", None)
    return canonical_hash(payload)


class ScopedContext(StrictModel):
    """Immutable snapshot of only the state scopes granted to a task."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    view_id: str = Field(default_factory=lambda: new_id("ctx"))
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    purpose: str | None = None
    state_scopes: tuple[str, ...] = ()
    entries: tuple[ContextEntry, ...] = ()
    scope_revisions: tuple[ScopeRevisionRef, ...] = ()
    exclusions: tuple[ContextExclusion, ...] = ()
    assembly_version: Literal["1.0.0"] = "1.0.0"
    assembly_hash: str | None = None

    def get(self, scope: str, key: str, default: Any = None) -> Any:
        for entry in self.entries:
            if entry.scope == scope and entry.key == key:
                return entry.value
        return default

    def has_scope(self, scope: str) -> bool:
        return scope in self.state_scopes


class ScopedContextBuilder:
    """Build a context view restricted to the task's permitted state scopes."""

    def build(
        self,
        *,
        run_id: str,
        task: TaskContract,
        available: Mapping[str, Mapping[str, Any]] | None,
    ) -> ScopedContext:
        source = available or {}
        entries: list[ContextEntry] = []
        excluded: list[ContextExclusion] = []
        allowed = tuple(sorted(set(task.permitted_scope.state_scopes)))
        for scope in allowed:
            values = source.get(scope)
            if not values:
                excluded.append(
                    ContextExclusion(scope=scope, reason="scope_not_available")
                )
                continue
            for key in sorted(values):
                entries.append(
                    ContextEntry(
                        scope=scope,
                        key=str(key),
                        value=copy.deepcopy(values[key]),
                    )
                )
        context = ScopedContext(
            run_id=run_id,
            task_id=task.task_id,
            state_scopes=allowed,
            entries=tuple(entries),
            exclusions=tuple(excluded),
        )
        return context.model_copy(update={"assembly_hash": _context_hash(context)})


class StateReader(Protocol):
    async def get(self, scope: StateScope, scope_id: str) -> StateEnvelope | None: ...


class StateContextAssembler:
    """Assemble immutable live context views from State Manager snapshots."""

    async def assemble(
        self,
        *,
        run_id: str,
        task: TaskContract,
        reader: StateReader,
        scope_ids: Mapping[str, str] | None = None,
        required_scopes: Sequence[str] = (),
        redact_fields: Mapping[str, Sequence[str]] | None = None,
        purpose: str | None = None,
    ) -> ScopedContext:
        resolved_ids = dict(scope_ids or {})
        redactions = {key: set(value) for key, value in (redact_fields or {}).items()}
        allowed = tuple(sorted(set(task.permitted_scope.state_scopes)))
        entries: list[ContextEntry] = []
        revisions: list[ScopeRevisionRef] = []
        exclusions: list[ContextExclusion] = []
        required = set(required_scopes)
        not_permitted = sorted(required - set(allowed))
        if not_permitted:
            raise ContextUnavailableError(
                "Required context scope is not permitted for this task",
                details={"scopes": not_permitted},
            )
        unknown_scopes = sorted(set(allowed) - set(STATE_SCOPES))
        if unknown_scopes:
            raise ContextUnavailableError(
                "Task permitted scope names unknown state scopes",
                details={"scopes": unknown_scopes},
            )

        for scope in allowed:
            scope_id = resolved_ids.get(scope)
            if scope_id is None:
                exclusions.append(
                    ContextExclusion(scope=scope, reason="scope_id_unresolved")
                )
                if scope in required:
                    raise ContextUnavailableError(
                        "Required context scope has no resolved scope id",
                        details={"scope": scope},
                    )
                continue
            envelope = await reader.get(cast(StateScope, scope), scope_id)
            if envelope is None:
                exclusions.append(
                    ContextExclusion(scope=scope, reason="snapshot_missing")
                )
                if scope in required:
                    raise ContextUnavailableError(
                        "Required context snapshot is missing",
                        details={"scope": scope, "scope_id": scope_id},
                    )
                continue
            revisions.append(
                ScopeRevisionRef(
                    scope=scope, scope_id=scope_id, revision=envelope.revision
                )
            )
            if envelope.tombstone:
                exclusions.append(
                    ContextExclusion(scope=scope, reason="state_tombstoned")
                )
                if scope in required:
                    raise ContextUnavailableError(
                        "Required context state is tombstoned",
                        details={"scope": scope, "scope_id": scope_id},
                    )
                continue
            for key in sorted(envelope.value):
                if key in redactions.get(scope, set()):
                    exclusions.append(
                        ContextExclusion(
                            scope=scope, key=str(key), reason="field_redacted"
                        )
                    )
                    continue
                entries.append(
                    ContextEntry(
                        scope=scope,
                        key=str(key),
                        value=copy.deepcopy(envelope.value[key]),
                    )
                )

        context = ScopedContext(
            run_id=run_id,
            task_id=task.task_id,
            purpose=purpose,
            state_scopes=allowed,
            entries=tuple(entries),
            scope_revisions=tuple(revisions),
            exclusions=tuple(exclusions),
        )
        return context.model_copy(update={"assembly_hash": _context_hash(context)})


__all__ = [
    "ContextEntry",
    "ContextExclusion",
    "ContextUnavailableError",
    "ScopeRevisionRef",
    "ScopedContext",
    "ScopedContextBuilder",
    "StateContextAssembler",
]
