# P1 Implementation Status — Contracts, Coordination, and Mock-Agent Harness

**Status:** Implemented for review  
**Date:** 2026-12-17  
**Scope:** Approved P1 slice only. No P2 State Manager/journal/execution port, no P3 policy
layers, no real model/provider wiring, and no P4/P5 work.

## Approval record

- The three Architecture Bake-Off recommendations were approved: centralized deterministic
  coordinator with optional single-level bounded delegation; hybrid typed/scoped state;
  in-process async execution with durable-ready journal/checkpoints behind a port.
- The owner chose **not** to initialize git or commit. The 2.0 baseline remains protected
  by existing tests, frozen checksum manifests, and the external baseline archive.
- P1 was authorized to create ADR-0001–ADR-0010 first, then the capability contracts and
  deterministic mock-agent harness.

All ten ADRs are accepted under [`adr/`](adr/).

## Implemented modules

| Path | Contents |
|---|---|
| `src/amxfl/coordination/descriptors.py` | `PermittedScope`, `CapabilityDescriptor`, side-effect classes, subset checks. |
| `src/amxfl/coordination/contracts.py` | `Budget`, `TaskContract`, `AgentResult`, `HandoffRecord`, `FailureInfo`, `ActionRequest`, `StateChangeProposal`. |
| `src/amxfl/coordination/agent.py` | `CapabilityAgent` boundary receiving only task contract + scoped context. |
| `src/amxfl/coordination/discovery.py` | `CapabilityRegistry` with explicit capability/version/contract resolution and fail-closed ambiguity/absence handling. |
| `src/amxfl/coordination/validation.py` | `ContractCatalog`, `HandoffValidator`, and `EnvelopeDeduplicator`: schema, identity, scope/budget narrowing, single-level delegation narrowing, status, action, state-proposal, and duplicate/conflicting-envelope checks. |
| `src/amxfl/coordination/protocols.py` | `StepSpec`, input/output references, declarative `OutputCondition`, `ReviewVerdict`, `ConflictPolicy`, `ConflictRecord`, `DelegationContract`, and safe condition evaluation. |
| `src/amxfl/coordination/traces.py` | `TraceEvent`, `CoordinationTrace`, `CoordinationRunResult` (including conflict records), async-safe monotonic `TraceRecorder` with hashes instead of raw content. |
| `src/amxfl/coordination/manager.py` | Centralized `CoordinationManager` implementing sequential delegation, parallel fan-out/join with optional aggregator and declared conflict policy (priority/quorum/unanimous, unresolved → `HELD`), review/verification with bounded revise cycles and optional validator, envelope duplicate suppression, and conditional escalation. |
| `src/amxfl/state/views.py` | Immutable `ScopedContext`/`ScopedContextBuilder` filtering state scopes and defensively copying values. |
| `tests/v3/support/` | Deterministic runtime helpers (ID factory, fake clock), seeded fail-closed fault injector, `ScriptedAgent`, `SlowAgent`, `MalformedAgent`, `ConflictAgent`, `ScopeEscalationAgent`, `ReviewerAgent`, `CrashAgent`, Pydantic contract models, and catalog/registry/manager harness. No network or model provider. |
| `tests/v3/` | 33 deterministic tests covering contracts, scoping, discovery, handoff validation, delegation narrowing, envelope dedup, conflict policies, all four protocols, failures, harness variants, and trace properties. |

## Verification

- Full test suite: `.venv/bin/python -m pytest -q` → **166 passed** (133 existing
  regression tests + 33 new v3 tests).
- `ruff check src/amxfl/coordination src/amxfl/state tests/v3` → **clean**.
- `mypy src/amxfl/coordination src/amxfl/state` (strict) → **clean**.
- Frozen manifests verify: `benchmarks/v1/SHA256SUMS`, `benchmarks/v2/SHA256SUMS`,
  `benchmarks/v3/SHA256SUMS`, `legacy/SHA256SUMS`.
- External baseline archive verifies against
  `359ab6043e552aaf5d8bb43669d42ab400273c5f776658839d80cb280e69b4ad`.
- Existing `AMXFL()` facade, existing tests, frozen benchmarks/legacy/paper trees, and
  package metadata were not modified.

## Explicitly not yet implemented (deferred)

- P2 State Manager, journal/checkpoint stores, atomic snapshot+journal commit, revision
  preconditions, context assembly from live state, and execution backend port/replay.
- P3 static/contextual/adaptive policy layers and policy explanation records.
- Provider-backed agents, model prompts, real retrieval, and OAuth/governance adapters.
- Recursive delegation or agent-created tasks (prohibited by ADR-0001).
- Experiment runs E0–E4, fault-injection schedules, and ablations.

## P1 review checks before P2

1. Confirm the contract models/field names and `1.0.0` schema labels are acceptable.
2. Confirm review/verification semantics: `revise` cycles bounded by `max_cycles`, ending
   in `held` with `review_cycle_limit`; reviewer `reject` ends in `rejected`.
3. Confirm conflict semantics: priority/quorum/unanimous policies over a declared output
   field; unresolved conflicts end in `held`/`conflict_unresolved`; records store hashes,
   rule versions, selection, and reason rather than raw outputs.
4. Confirm P2 entry scope: State Manager + append-only journal/checkpoints + execution
   backend port with deterministic control replay, still using mock agents only.
