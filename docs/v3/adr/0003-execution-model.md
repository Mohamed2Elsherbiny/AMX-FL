# ADR-0003 — Execution Model

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner (bake-off recommendations approved)  
**Related:** ADR-0002, ADR-0008

## Context

The proposal favors initial in-process implementations with transport/storage-independent
contracts. Durable cross-process workflow infrastructure would add queues, leases, clocks,
and deployment dependencies before coordination/state semantics are validated.

## Decision

Adopt a **hybrid durable-ready execution architecture**:

- P1/P2 use an in-process async execution backend behind an explicit execution port.
- Runs record a persistent-ready run journal and checkpoints at lifecycle/handoff
  boundaries; P1/P2 may use in-memory or local file adapters, with no queue or external
  workflow engine dependency.
- Resume reconstructs from the last committed checkpoint and never re-runs recorded
  completed tasks or duplicates side effects. Non-idempotent actions with unknown outcome
  become explicit reconciliation/`HELD` items.
- Deterministic control replay uses recorded run manifests (versions, hashes, seed, fake
  clock, fault schedule, recorded agent results) and does not re-invoke live models.
- A cross-process backend may later implement the same port and must pass the same fault
  and replay conformance suite.

## Consequences

- P1/P2 tests remain fast and deterministic without infrastructure.
- Crash recovery is simulated/testable at checkpoint boundaries before real distributed
  infrastructure exists.
- Budget/deadline/cancellation/idempotency semantics must be modeled now rather than
  retrofitted after distributed execution.
