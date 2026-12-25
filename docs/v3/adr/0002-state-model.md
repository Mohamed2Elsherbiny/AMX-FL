# ADR-0002 — State Model

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner (bake-off recommendations approved)  
**Related:** ADR-0003, ADR-0007

## Context

Agents need context without sharing one mutable memory object. Workflow history, adaptive
policy explanation, replay, and privacy erasure require more than in-memory snapshots, but
full event sourcing adds projection, migration, and eventual-consistency complexity before
the event taxonomy is stable.

## Decision

Adopt **hybrid typed/scoped state**:

- Immutable, typed, versioned snapshots per scope (`framework_run`, `session`,
  `environment`, `learner`, `group`, `task`, `agent_run`, `knowledge`, policy/audit),
  each with a monotonically increasing revision.
- A single State Manager is the only commit authority. Agents may only return typed
  state-change proposals from validated results; they receive no store handle and cannot
  mutate execution state.
- Each committed transition atomically updates the snapshot and appends a
  content-minimized, causally linked journal event (with optimistic `expected_revision`
  checks). Journal records versions, hashes, provenance references, and actor/task/policy
  links, not raw sensitive content.
- Agents receive immutable, redacted `ContextView` read models limited to contract-declared
  scopes/fields.
- Snapshots are authoritative for current execution reads; the journal is authoritative
  for audit, provenance, replay, and consistency rebuild. Rebuilding from checkpoint plus
  journal must reproduce the snapshot.
- Raw governed content lives in a separate content store so retention/erasure can delete
  content and append a tombstone without rewriting audit structure.

## Consequences

- Current state stays directly testable and transactional without full event-sourcing
  projections.
- Every state change has an auditable cause and revision precondition.
- Storage adapters must support atomic snapshot+journal commit or fail closed.
- P1 provides scoped read-view contracts; full State Manager and journal integration are
  completed in P2.
