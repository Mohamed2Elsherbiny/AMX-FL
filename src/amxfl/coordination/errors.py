"""Typed errors for v3 coordination contracts and protocols."""
from __future__ import annotations

from amxfl.core.errors import AMXFLError


class CoordinationError(AMXFLError):
    """Base error for coordination-layer failures."""

    code = "coordination_error"


class CapabilityNotFoundError(CoordinationError):
    code = "capability_not_found"


class AmbiguousCapabilityError(CoordinationError):
    code = "ambiguous_capability"


class ContractValidationError(CoordinationError):
    code = "contract_validation_error"


class InputBindingError(CoordinationError):
    code = "input_binding_failed"


class InvalidWorkflowError(CoordinationError):
    code = "invalid_workflow"


class ConditionEvaluationError(CoordinationError):
    code = "condition_evaluation_failed"
