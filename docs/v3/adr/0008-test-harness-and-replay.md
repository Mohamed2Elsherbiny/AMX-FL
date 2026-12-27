# ADR-0008 — Test Harness and Replay

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** ADR-0003, ADR-0005

## Context

Model non-determinism obscures coordination/runtime defects. Engineering-first validation
requires deterministic mock agents, fault injection, and replay before real provider wiring.

## Decision

- Build a deterministic mock-agent harness under `tests/v3/support/` before connecting any
  real provider or model.
- Harness provides scripted capability agents, dynamic handler agents, failure/malformed/
  scope-escalation variants, duplicate/ambiguous registrations, fake clock hooks, and
  deterministic seeded fault scheduling by `(seed, step/event)`.
- P1/P2 tests use no network or model provider. Existing `FakeProvider` may supplement
  unit tests but does not replace capability-level fault injection.
- Test assertions cover terminal status, lifecycle events, handoff validation, scope/
  budget containment, trace completeness, and forbidden transitions.
- Replay distinguishes:
  1. deterministic control replay using recorded outputs/manifests (required by P2),
  2. snapshot consistency rebuild from checkpoint+journal,
  3. optional stochastic re-execution (not claimed bit-identical).
- Production codes must not contain test-only `if` branches; fault hooks are adapters/
  injected ports, disabled fail-closed in normal configuration.

## Consequences

- Coordination and invariant defects are isolated from LLM quality/variance.
- P2 can simulate crashes, duplicates, timeouts, and stale results reproducibly.
