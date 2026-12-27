"""Shared catalog/registry setup for deterministic P1 tests."""
from __future__ import annotations

from amxfl.coordination import CapabilityRegistry, ContractCatalog, CoordinationManager
from tests.v3.support.models import (
    AggregateInput,
    EscalationInput,
    EscalationOutput,
    ReviewInput,
    ReviewOutput,
    ReviewProducerInput,
    StageInput,
    TextInput,
    TextOutput,
    ValidatorInput,
)


def standard_catalog() -> ContractCatalog:
    catalog = ContractCatalog()
    catalog.register_input("text.in.v1", TextInput)
    catalog.register_input("stage.in.v1", StageInput)
    catalog.register_input("aggregate.in.v1", AggregateInput)
    catalog.register_input("review_producer.in.v1", ReviewProducerInput)
    catalog.register_input("review.in.v1", ReviewInput)
    catalog.register_input("validator.in.v1", ValidatorInput)
    catalog.register_input("escalation.in.v1", EscalationInput)

    catalog.register_output("text.out.v1", TextOutput)
    catalog.register_output("review.out.v1", ReviewOutput)
    catalog.register_output("escalation.out.v1", EscalationOutput)
    return catalog


def make_runtime() -> tuple[ContractCatalog, CapabilityRegistry, CoordinationManager]:
    catalog = standard_catalog()
    registry = CapabilityRegistry()
    manager = CoordinationManager(registry=registry, contracts=catalog)
    return catalog, registry, manager
