# P2 Implementation Status — State Manager, Journal/Checkpoints, Execution Port, and Replay

**Status:** Implemented for review  
**Date:** 2026-12-19  
**Scope:** Approved P2 slice only. Mock/deterministic agents only; no real model/provider
wiring, no cross-process/distributed backend, no P3 policy layers, and no P4/P5 work.

## Implemented modules

| Path | Contents |
|---|---|
| `src/amxfl/state/models.py` | Versioned state scopes, immutable `StateEnvelope` snapshots, `StateProposal`, revisioned `CommitResult`. |
| `src/amxfl/state/manager.py` | Sole commit authority `StateManager`: optimistic `expected_revision` checks, idempotent proposal IDs, atomic content→journal→snapshot commit with abort/rollback, conditional update hooks, erasure via content deletion + tombstone event, snapshot rebuild and mismatch verification. |
| `src/amxfl/state/memory.py` | In-memory snapshot, content, and checkpoint-compatible storage adapters with defensive copies. |
| `src/amxfl/state/views.py` | Immutable scoped `ScopedContext` views and `StateContextAssembler` with explicit scope filtering, redaction, exclusion reasons, required-scope fail-closed checks, and assembly hashing. |
| `src/amxfl/runtime/lifecycle.py` | Run/task lifecycle state machines, transition tables, invalid-transition errors, causal lifecycle events. |
| `src/amxfl/runtime/journal.py` | Append-only per-run hash-chained journal with typed events, deterministic event hashing, chain verification, duplicate-id handling, and transactional `discard_last` for state commit abort. |
| `src/amxfl/runtime/checkpoints.py` | Immutable run/step checkpoints, reconciliation items, copy-isolated checkpoint store with consistency and latest-by-journal-sequence lookup. |
| `src/amxfl/runtime/execution.py` | `ExecutionBackend` port, local async backend with deadline/cancellation propagation, `AttemptGuard` stale-attempt rejection, `ActionBroker` authorization/allow-list/idempotency/action fault hooks, and deterministic idempotency keys. |
| `src/amxfl/runtime/faults.py` | Fail-closed fault port, no-op production injector, explicit/seed-derived deterministic schedules. |
| `src/amxfl/runtime/workflow.py` | Declarative `WorkflowSpec` and `RecoveryPolicy` for bounded supervised execution. |
| `src/amxfl/runtime/supervisor.py` | `RuntimeSupervisor`: workflow/task validation, context assembly, dispatch, bounded retries, provider/malformed/cancellation handling, action brokering, state proposals through the State Manager, bounded budgets/deadlines, checkpointing, crash resume, journaling, and run manifests. |
| `src/amxfl/runtime/replay.py` | `RunManifest`, recorded agent outcomes/action outputs, deterministic control replay and normalized fingerprint comparison. |
| `src/amxfl/runtime/errors.py`, `src/amxfl/runtime/__init__.py`, `src/amxfl/state/__init__.py` | Typed runtime/state errors and public subpackage exports. |

## Test suite additions

- `tests/v3/test_state_manager_p2.py` — 10 tests covering state commits, deep merge and
  revisioning, idempotent proposal replay, minimal journal metadata, optimistic revision
  conflict, rebuild consistency and tamper detection, content erasure/tombstones,
  commit-hook rollback, context redaction/scope fail-closed checks, lifecycle transition
  tables, journal hash-chain/duplicate behavior, checkpoint consistency, and fault
  scheduling.
- `tests/v3/test_runtime_supervisor_p2.py` — 24 tests covering end-to-end supervised
  runs, action/state commits, deterministic replay, malformed/crashing agents, retryable
  provider failure, agent timeout exhaustion, duplicate delivery suppression, revision
  conflicts, cancellation/late results, crash/resume at six boundaries, non-idempotent
  action reconciliation, journal/checkpoint/state-commit/policy faults, budgets/deadlines,
  invalid contracts/scopes/capability resolution, input bindings, context redaction and
  required-scope leaks, action fault replay, replay mismatch fail-closed behavior,
  completed-run resume skipping, journal corruption, and stale attempt guards.

## Fault-injection suite coverage (`03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md` §5)

| Fault class | Primary P2/P1 deterministic tests |
|---|---|
| Agent timeout | `test_agent_timeout_cancels_and_exhausts_attempts_without_late_commit` |
| Malformed / incomplete output | `test_malformed_and_crashing_agents_fail_closed_with_replay_match`; P1 `MalformedAgent` guard tests |
| Invalid handoff contract | `test_invalid_scope_handoff_and_missing_or_ambiguous_capability_reject` (bad input, scope widening, input binding, ambiguity/absence) |
| Conflicting recommendations | P1 `test_priority_conflict_policy_selects_declared_branch...`, `test_quorum_conflict_policy_resolves_or_holds_deterministically`, `test_unanimous_conflict_policy_holds_on_disagreement` |
| Duplicate / out-of-order delivery | `test_duplicate_result_delivery_is_suppressed_and_effect_committed_once`, `test_journal_corruption_checkpoint_absence_and_attempt_guard`; P1 `EnvelopeDeduplicator` tests |
| Missing / stale context | `test_redaction_and_context_scope_leak_fail_closed`; `test_state_revision_conflict_holds_without_overwrite_and_replays` |
| Invalid permission / scope escalation | `test_invalid_scope_handoff_and_missing_or_ambiguous_capability_reject`; `test_redaction_and_context_scope_leak_fail_closed`; P1 scope-escalation guard |
| State version conflict | `test_state_revision_conflict_holds_without_overwrite_and_replays`; state-manager conflict test |
| Provider failure | `test_malformed_and_crashing_agents_fail_closed_with_replay_match`; `test_retryable_agent_failure_recovers_on_bounded_retry` |
| Crash / restart between boundaries | `test_crash_at_boundaries_resumes_without_duplicate_state_commit` (6 boundaries); `test_crash_after_non_idempotent_action_holds_for_reconciliation` |
| Journal / checkpoint / sink failure | `test_checkpoint_and_journal_faults_fail_closed_consistently`; `test_state_commit_and_policy_faults_fail_closed`; state-manager rollback tests |
| Cancellation / late completion | `test_cancellation_stops_inflight_attempt_and_rejects_late_result`; `test_action_faults_fail_closed_and_replay_without_reexecution` |
| Budget / deadline exhaustion | `test_budget_and_deadline_exhaustion_stop_before_dispatch` |
| Invalid / unknown policy version | `test_state_commit_and_policy_faults_fail_closed` (missing/unsupported structural version and policy-evaluation fault) |
| Review cycle never resolves | P1 `test_review_protocol_holds_at_cycle_limit_and_rejects_on_reject` (bounded revise cycles → `HELD`) |
| Capability ambiguity / absence | `test_invalid_scope_handoff_and_missing_or_ambiguous_capability_reject` |
| Redaction / scope leak attempt | `test_redaction_and_context_scope_leak_fail_closed`; state-manager context assembly tests |

## Invariant enforcement notes

- **I1:** Agents return only typed results/actions/proposals; only `StateManager.apply`
  commits snapshots, with revision checks, idempotent proposal IDs, and journal linkage.
- **I2:** Scope/contract validation occurs pre-dispatch and post-return; actions require
  broker allow-list + task scope; state proposals require task/workflow scope; context
  scope leaks fail closed.
- **I3:** Workflow/step budgets, deadlines, token/tool-call checks, recovery bounds, and
  output contracts are enforced before any commit or next dispatch.
- **I4:** Run/task transitions, dispatches, results, handoffs, recoveries, faults, actions,
  state commits, and checkpoints are journaled with causal metadata; crash resume reuses
  checkpoint + idempotent state/action records; stale/cancelled attempts cannot commit.
- **I5:** Structural policy version is required and checked fail-closed; adaptive/
  explanatory policy layers remain P3 with no claim of completion here.
- **I6:** v3 additions stay in separate packages and use deterministic mock agents only;
  RAR/domain code is not imported by `coordination/`, `runtime/`, or `state/`.

## Verification

- Full test suite: `.venv/bin/python -m pytest -q` → **200 passed** (133 existing
  regression tests + 33 P1 tests + 10 P2 state tests + 24 P2 runtime tests).
- `.venv/bin/ruff check src/amxfl/runtime src/amxfl/state tests/v3` → **clean**.
- `.venv/bin/mypy --strict src/amxfl/runtime src/amxfl/state` → **clean** (16 source files).
- Frozen manifests verify: `benchmarks/v1/SHA256SUMS`, `benchmarks/v2/SHA256SUMS`,
  `benchmarks/v3/SHA256SUMS`, `legacy/SHA256SUMS`.
- External baseline archive verifies at SHA-256
  `359ab6043e552aaf5d8bb43669d42ab400273c5f776658839d80cb280e69b4ad`.
- Existing `AMXFL()` facade, existing tests, frozen benchmarks/legacy/paper trees, and
  package metadata were not modified; no git repository was initialized or commits made.

## Explicitly deferred

- P3 static/contextual/adaptive policy layers, decision-record explanations, uncertainty/
  hold/escalation policies, and adaptation promotion/rollback.
- Real provider/model agents and network-backed tool adapters.
- Cross-process/distributed durable execution backend (the execution, journal, checkpoint,
  snapshot, and content-store ports are ready for later adapters).
- Recursive delegation, agent-created tasks, or dynamic permission widening.
- P4 RAR/WebXR adapter migration and P5 E0–E4 experiments/ablations.

## P2 review checks

1. Confirm state scope/commit/tombstone and context-view semantics are acceptable.
2. Confirm supervisor retry/held/failed/cancelled policy decisions and reconciliation items
   match intended operational semantics.
3. Confirm deterministic control replay (recorded outcomes + recorded action payloads) and
   normalized comparison fields are acceptable.
4. Confirm P3 entry scope: layered static/contextual/adaptive policies with explanation
   records and fail-closed uncertainty handling.
