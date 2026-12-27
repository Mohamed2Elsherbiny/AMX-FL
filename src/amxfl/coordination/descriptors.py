"""Capability descriptors and permission scopes for v3 coordination."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from amxfl.core.contracts import StrictModel

SideEffectClass = Literal[
    "none",
    "read",
    "state_proposal",
    "external_idempotent",
    "external_non_idempotent",
]


class PermittedScope(StrictModel):
    """Narrowable permissions granted to a capability invocation.

    The descriptor's scope is the agent's ceiling. A task contract's scope must be a
    subset of that ceiling and of its parent workflow's scope.
    """

    state_scopes: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    data_classes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_unique_entries(self) -> PermittedScope:
        for name, entries in (
            ("state_scopes", self.state_scopes),
            ("actions", self.actions),
            ("data_classes", self.data_classes),
        ):
            if any(not entry.strip() for entry in entries):
                raise ValueError(f"{name} entries must be non-empty strings")
            if len(entries) != len(set(entries)):
                raise ValueError(f"{name} must not contain duplicates")
        return self

    def is_subset_of(self, other: PermittedScope) -> bool:
        """Return True when every grant in this scope exists in ``other``."""
        return (
            set(self.state_scopes) <= set(other.state_scopes)
            and set(self.actions) <= set(other.actions)
            and set(self.data_classes) <= set(other.data_classes)
        )

    def allows_action(self, action_id: str) -> bool:
        return action_id in self.actions

    def allows_state_scope(self, scope: str) -> bool:
        return scope in self.state_scopes


class CapabilityDescriptor(StrictModel):
    """Immutable description of what an agent capability can do and may access."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    descriptor_version: str = Field(default="1.0.0", min_length=1)
    capability_id: str = Field(min_length=1)
    capability_version: str = Field(min_length=1)
    description: str = ""
    input_contract: str = Field(min_length=1)
    output_contract: str = Field(min_length=1)
    permitted_scope: PermittedScope = Field(default_factory=PermittedScope)
    side_effect_class: SideEffectClass = "none"
    supports_parallel: bool = True
    deterministic: bool = True
