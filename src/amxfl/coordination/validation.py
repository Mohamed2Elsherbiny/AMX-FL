"""Contract catalog and fail-closed handoff validation for v3 coordination."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from amxfl.coordination.contracts import (
    AgentResult,
    Budget,
    TaskContract,
)
from amxfl.coordination.descriptors import CapabilityDescriptor, PermittedScope
from amxfl.coordination.errors import ContractValidationError, CoordinationError
from amxfl.coordination.protocols import DelegationContract
from amxfl.observability.tracing import canonical_hash


class EnvelopeDeduplicator:
    """Detects duplicate or conflicting result envelopes by task attempt key."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, str, int], str] = {}

    def classify(
        self,
        *,
        run_id: str,
        task_id: str,
        attempt: int,
        result: AgentResult,
    ) -> Literal["accepted", "duplicate", "conflict"]:
        key = (run_id, task_id, attempt)
        digest = canonical_hash(result.model_dump(mode="json"))
        existing = self._seen.get(key)
        if existing is None:
            self._seen[key] = digest
            return "accepted"
        if existing == digest:
            return "duplicate"
        return "conflict"

    def reset(self) -> None:
        self._seen.clear()


class ContractCatalog:
    """Registry of versioned Pydantic input and output contract models."""

    def __init__(self) -> None:
        self._inputs: dict[str, type[BaseModel]] = {}
        self._outputs: dict[str, type[BaseModel]] = {}

    @staticmethod
    def _check_model(model: type[BaseModel]) -> None:
        if not isinstance(model, type) or not issubclass(model, BaseModel):
            raise TypeError("Contract model must be a Pydantic BaseModel subclass")

    def register_input(self, contract_id: str, model: type[BaseModel]) -> None:
        if contract_id in self._inputs:
            raise CoordinationError(
                f"Input contract {contract_id!r} is already registered",
                details={"contract_id": contract_id},
            )
        self._check_model(model)
        self._inputs[contract_id] = model

    def register_output(self, contract_id: str, model: type[BaseModel]) -> None:
        if contract_id in self._outputs:
            raise CoordinationError(
                f"Output contract {contract_id!r} is already registered",
                details={"contract_id": contract_id},
            )
        self._check_model(model)
        self._outputs[contract_id] = model

    def ensure_output_contract(self, contract_id: str) -> None:
        if contract_id not in self._outputs:
            raise ContractValidationError(
                f"Unknown output contract {contract_id!r}",
                details={"output_contract": contract_id},
            )

    def _validate(
        self,
        registry: dict[str, type[BaseModel]],
        kind: str,
        contract_id: str,
        value: Any,
    ) -> dict[str, Any]:
        model = registry.get(contract_id)
        if model is None:
            raise ContractValidationError(
                f"Unknown {kind} contract {contract_id!r}",
                details={f"{kind}_contract": contract_id},
            )
        try:
            validated = model.model_validate(value)
        except ValidationError as exc:
            raise ContractValidationError(
                f"{kind.capitalize()} contract {contract_id!r} validation failed",
                details={
                    f"{kind}_contract": contract_id,
                    "errors": exc.errors(include_url=False),
                },
            ) from exc
        dumped = validated.model_dump(mode="python")
        if not isinstance(dumped, dict):
            raise ContractValidationError(
                f"{kind.capitalize()} contract {contract_id!r} must model a mapping",
                details={f"{kind}_contract": contract_id},
            )
        return dumped

    def validate_input(self, contract_id: str, value: Any) -> dict[str, Any]:
        return self._validate(self._inputs, "input", contract_id, value)

    def validate_output(self, contract_id: str, value: Any) -> dict[str, Any]:
        return self._validate(self._outputs, "output", contract_id, value)


class HandoffValidator:
    """Validates task contracts before dispatch and agent results after return."""

    def __init__(self, catalog: ContractCatalog) -> None:
        self.catalog = catalog

    @staticmethod
    def validate_scope_narrowing(
        child: PermittedScope,
        parent: PermittedScope,
        *,
        label: str = "task",
    ) -> None:
        if not child.is_subset_of(parent):
            raise ContractValidationError(
                f"{label} permitted scope exceeds parent scope",
                details={
                    "state_scopes": {
                        "child": list(child.state_scopes),
                        "parent": list(parent.state_scopes),
                    },
                    "actions": {
                        "child": list(child.actions),
                        "parent": list(parent.actions),
                    },
                    "data_classes": {
                        "child": list(child.data_classes),
                        "parent": list(parent.data_classes),
                    },
                },
            )

    @staticmethod
    def validate_budget_within(child: Budget, parent: Budget) -> None:
        checks = (
            ("deadline_ms", child.deadline_ms, parent.deadline_ms),
            ("max_tokens", child.max_tokens, parent.max_tokens),
            ("max_attempts", child.max_attempts, parent.max_attempts),
            ("max_tool_calls", child.max_tool_calls, parent.max_tool_calls),
        )
        for name, child_value, parent_value in checks:
            if child_value > parent_value:
                raise ContractValidationError(
                    f"Task budget {name} exceeds workflow budget",
                    details={
                        "field": name,
                        "task": child_value,
                        "workflow": parent_value,
                    },
                )

    def validate_delegation(
        self,
        delegation: DelegationContract,
        *,
        parent_budget: Budget,
        parent_scope: PermittedScope,
        parent_depth: int = 0,
    ) -> None:
        """Enforce single-level delegation with narrowed scope and budget."""
        if parent_depth >= 1:
            raise ContractValidationError(
                "Recursive delegation is prohibited in P1/P2",
                details={"parent_depth": parent_depth},
            )
        if delegation.delegation_depth != parent_depth + 1 or delegation.delegation_depth > 1:
            raise ContractValidationError(
                "Delegation depth exceeds the single-level limit",
                details={
                    "parent_depth": parent_depth,
                    "delegation_depth": delegation.delegation_depth,
                },
            )
        self.validate_budget_within(delegation.budget, parent_budget)
        self.validate_scope_narrowing(
            delegation.permitted_scope, parent_scope, label="delegated workflow"
        )

    def validate_task(
        self,
        task: TaskContract,
        descriptor: CapabilityDescriptor,
    ) -> dict[str, Any]:
        """Validate a task contract against the selected capability descriptor.

        Returns the schema-validated, normalized structured input.
        """
        if task.capability != descriptor.capability_id:
            raise ContractValidationError(
                "Task capability does not match selected agent descriptor",
                details={"task": task.capability, "agent": descriptor.capability_id},
            )
        if task.capability_version != descriptor.capability_version:
            raise ContractValidationError(
                "Task capability version does not match selected agent descriptor",
                details={
                    "task": task.capability_version,
                    "agent": descriptor.capability_version,
                },
            )
        if task.input_contract != descriptor.input_contract:
            raise ContractValidationError(
                "Task input contract does not match agent descriptor",
                details={
                    "task": task.input_contract,
                    "agent": descriptor.input_contract,
                },
            )
        if task.output_contract != descriptor.output_contract:
            raise ContractValidationError(
                "Task output contract does not match agent descriptor",
                details={
                    "task": task.output_contract,
                    "agent": descriptor.output_contract,
                },
            )
        if not task.permitted_scope.is_subset_of(descriptor.permitted_scope):
            raise ContractValidationError(
                "Task permitted scope exceeds agent's declared permission ceiling",
                details={"capability": descriptor.capability_id},
            )
        self.catalog.ensure_output_contract(task.output_contract)
        return self.catalog.validate_input(task.input_contract, task.structured_input)

    def validate_result(
        self,
        task: TaskContract,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        result: AgentResult,
    ) -> AgentResult:
        """Validate a returned envelope and return it with normalized output."""
        if result.task_id != task.task_id:
            raise ContractValidationError(
                "Agent result task_id does not match task contract",
                details={"expected": task.task_id, "received": result.task_id},
            )
        if result.attempt != task.attempt:
            raise ContractValidationError(
                "Agent result attempt does not match task contract",
                details={"expected": task.attempt, "received": result.attempt},
            )
        if result.agent_id != agent_id:
            raise ContractValidationError(
                "Agent result identity does not match the selected agent",
                details={"expected": agent_id, "received": result.agent_id},
            )
        if result.status not in task.allowed_statuses:
            raise ContractValidationError(
                f"Agent result status {result.status!r} is not allowed by the task contract",
                details={"allowed_statuses": list(task.allowed_statuses)},
            )

        if result.status != "ok":
            if result.output or result.actions or result.state_proposals:
                raise ContractValidationError(
                    "Non-ok agent results must not carry output, actions, or state proposals",
                    details={"status": result.status},
                )
            return result

        normalized_output = self.catalog.validate_output(
            task.output_contract, result.output
        )

        if result.actions:
            if descriptor.side_effect_class not in (
                "external_idempotent",
                "external_non_idempotent",
            ):
                raise ContractValidationError(
                    "Agent requested an action but its side-effect class does not allow actions",
                    details={"side_effect_class": descriptor.side_effect_class},
                )
            for action in result.actions:
                if not task.permitted_scope.allows_action(action.action_id):
                    raise ContractValidationError(
                        f"Action {action.action_id!r} is outside the task's permitted scope",
                        details={"action_id": action.action_id},
                    )

        if result.state_proposals:
            if descriptor.side_effect_class != "state_proposal":
                raise ContractValidationError(
                    "Agent returned state proposals but its side-effect class does not allow them",
                    details={"side_effect_class": descriptor.side_effect_class},
                )
            for proposal in result.state_proposals:
                if proposal.task_id != task.task_id:
                    raise ContractValidationError(
                        "State proposal task_id does not match task contract",
                        details={
                            "expected": task.task_id,
                            "received": proposal.task_id,
                        },
                    )
                if not task.permitted_scope.allows_state_scope(proposal.scope):
                    raise ContractValidationError(
                        f"State scope {proposal.scope!r} is outside the task's permitted scope",
                        details={"scope": proposal.scope},
                    )

        return result.model_copy(update={"output": normalized_output})
