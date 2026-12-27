# ADR-0005 — Contract Validation

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** ADR-0001, ADR-0002

## Context

Invariant I3 requires every coordination handoff to use a validated contract containing
task identity, capability, structured input, deadline/budget, output contract, permitted
scope, and status/result contract. Invariant I2 requires declared permissions.

## Decision

- Every dispatch uses an immutable `TaskContract` with at least: `task_id`,
  `workflow_run_id`, `step_id`, capability and version, input/output contract IDs,
  structured input, budget/deadline, permitted scope, allowed result statuses, result
  contract, attempt, trace/causation IDs, and optional policy decision reference.
- A shared handoff validator performs:
  - pre-dispatch capability/version/contract match, input schema validation, budget
    bounds, and permission/scope containment against the selected descriptor and parent
    workflow;
  - post-return identity/attempt match, status contract check, output schema validation,
    and action/state-proposal scope checks.
- Contract models are registered in a contract catalog; unknown contracts fail closed.
- Invalid handoffs never produce workflow transitions or downstream invocation. Rejections
  are recorded as handoff/trace records.
- Delegation and protocol steps may only narrow scope and budget relative to the parent;
  widening fails validation.

## Consequences

- Agents can be discovered and invoked without hard-coded class dependencies while still
  being strictly bounded.
- Contract IDs/versions must be registered for every capability.
- P1 implements these checks deterministically; policy authorization is integrated later
  without weakening validation.
