"""Protocol specifications and declarative conditions for v3 coordination."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from amxfl.coordination.contracts import Budget
from amxfl.coordination.descriptors import PermittedScope
from amxfl.coordination.errors import ConditionEvaluationError
from amxfl.core.contracts import StrictModel, new_id

ConditionOperator = Literal[
    "eq",
    "ne",
    "lt",
    "lte",
    "gt",
    "gte",
    "in",
    "not_in",
    "truthy",
    "falsy",
]


class StepOutputRef(StrictModel):
    """Reference to a prior step's validated output."""

    step_id: str = Field(min_length=1)
    field: str | None = None


class StepSpec(StrictModel):
    """Declarative workflow step bound to a capability, contract, scope, and budget."""

    step_id: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    capability_version: str = Field(min_length=1)
    input_contract: str = Field(min_length=1)
    output_contract: str = Field(min_length=1)
    structured_input: dict[str, Any] = Field(default_factory=dict)
    input_refs: dict[str, StepOutputRef] = Field(default_factory=dict)
    budget: Budget
    permitted_scope: PermittedScope = Field(default_factory=PermittedScope)
    explicit_agent_id: str | None = None

    @model_validator(mode="after")
    def _validate_disjoint_inputs(self) -> StepSpec:
        overlap = set(self.structured_input) & set(self.input_refs)
        if overlap:
            raise ValueError(
                "structured_input and input_refs must not define the same keys: "
                + ", ".join(sorted(overlap))
            )
        return self


class OutputCondition(StrictModel):
    """Deterministic condition evaluated on a validated output mapping."""

    field: str = Field(min_length=1)
    operator: ConditionOperator
    value: Any = None


class ReviewVerdict(StrictModel):
    """Typed reviewer outcome used by the review-verification protocol."""

    verdict: Literal["accept", "revise", "reject"]
    feedback: str = ""


ConflictPolicyKind = Literal["priority", "quorum", "unanimous"]


class ConflictPolicy(StrictModel):
    """Declared deterministic rule for incompatible parallel branch conclusions."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_id: str = Field(default="conflict_policy", min_length=1)
    policy_version: str = Field(default="1.0.0", min_length=1)
    kind: ConflictPolicyKind
    decision_field: str = Field(default="verdict", min_length=1)
    priority_step_ids: tuple[str, ...] = ()
    quorum: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_rule(self) -> ConflictPolicy:
        if any(not step_id.strip() for step_id in self.priority_step_ids):
            raise ValueError("priority_step_ids entries must be non-empty")
        if len(self.priority_step_ids) != len(set(self.priority_step_ids)):
            raise ValueError("priority_step_ids must not contain duplicates")
        if self.kind == "priority" and not self.priority_step_ids:
            raise ValueError("priority conflict policy requires priority_step_ids")
        if self.kind != "priority" and self.priority_step_ids:
            raise ValueError("priority_step_ids are only valid for priority policies")
        if self.kind == "quorum":
            if self.quorum is None:
                raise ValueError("quorum conflict policy requires a quorum")
        elif self.quorum is not None:
            raise ValueError("quorum is only valid for quorum policies")
        return self


class ConflictRecord(StrictModel):
    """Audit record for one evaluated parallel conflict."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    conflict_id: str = Field(default_factory=lambda: new_id("conflict"))
    run_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    kind: ConflictPolicyKind
    decision_field: str = Field(min_length=1)
    branch_output_hashes: dict[str, str] = Field(default_factory=dict)
    observed_value_hashes: dict[str, str] = Field(default_factory=dict)
    resolved: bool
    selected_step_id: str | None = None
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_resolution(self) -> ConflictRecord:
        if self.resolved and self.selected_step_id is None:
            raise ValueError("resolved conflicts must identify selected_step_id")
        if not self.resolved and self.selected_step_id is not None:
            raise ValueError("unresolved conflicts must not identify selected_step_id")
        return self


class DelegationContract(StrictModel):
    """Single-level bounded delegation contract for a predeclared subworkflow."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    delegation_id: str = Field(default_factory=lambda: new_id("delegation"))
    parent_run_id: str = Field(min_length=1)
    parent_task_id: str = Field(min_length=1)
    parent_step_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    workflow_version: str = Field(min_length=1)
    input_contract: str = Field(min_length=1)
    output_contract: str = Field(min_length=1)
    budget: Budget
    permitted_scope: PermittedScope = Field(default_factory=PermittedScope)
    delegation_depth: Literal[1] = 1
    trace_id: str = Field(min_length=1)
    policy_decision_id: str | None = None


def evaluate_condition(condition: OutputCondition, output: dict[str, Any]) -> bool:
    """Evaluate a declarative condition; missing inputs fail closed."""
    if condition.field not in output:
        raise ConditionEvaluationError(
            f"Condition field {condition.field!r} is missing from output",
            details={"field": condition.field},
        )
    actual = output[condition.field]
    expected = condition.value
    operator = condition.operator
    try:
        if operator == "eq":
            return bool(actual == expected)
        if operator == "ne":
            return bool(actual != expected)
        if operator == "lt":
            return bool(actual < expected)
        if operator == "lte":
            return bool(actual <= expected)
        if operator == "gt":
            return bool(actual > expected)
        if operator == "gte":
            return bool(actual >= expected)
        if operator in ("in", "not_in"):
            if not isinstance(expected, (list, tuple, set, frozenset, str, dict)):
                raise ConditionEvaluationError(
                    "Condition value for membership operator must be a collection",
                    details={"field": condition.field, "operator": operator},
                )
            contained = bool(actual in expected)
            return contained if operator == "in" else not contained
        if operator == "truthy":
            return bool(actual)
        if operator == "falsy":
            return not bool(actual)
    except TypeError as exc:
        raise ConditionEvaluationError(
            "Condition comparison failed for incompatible types",
            details={"field": condition.field, "operator": operator},
        ) from exc
    raise ConditionEvaluationError(
        f"Unsupported condition operator {operator!r}",
        details={"operator": operator},
    )
