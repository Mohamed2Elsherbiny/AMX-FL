# AMX-FL 2.0 → 3.0 — Migration and P0–P2 Development Plan

**Status:** Reference migration plan (P0 record)  
**Date:** 2026-12-17  
**Governing proposal:** P0 project proposal (internal design brief, not included in this publication)  
**Architecture and research inputs:** `docs/v3/01_ARCHITECTURE_BAKE_OFF.md`,
`docs/v3/02_ARCHITECTURE_SPEC.md`, `docs/v3/03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md`

---

## 1. Baseline audit (read-only)

### 1.1 Verified baseline state

| Check | Result |
|---|---|
| `src/amxfl` size | 9,464 lines across 59 Python modules (excluding `__pycache__`). |
| Existing tests | `.venv/bin/python -m pytest -q` → **133 passed**. |
| Frozen v1 manifest | `benchmarks/v1/SHA256SUMS` verifies. |
| Frozen v2 manifest | `benchmarks/v2/SHA256SUMS` verifies. |
| Frozen v3 manifest | `benchmarks/v3/SHA256SUMS` verifies. |
| Frozen legacy manifest | `legacy/SHA256SUMS` verifies. |
| External 2.0/1.x baseline archive | `VRChat-main-baseline-2026-12-15.tar.gz` (external archive, not distributed) verifies at SHA-256 `359ab6043e552aaf5d8bb43669d42ab400273c5f776658839d80cb280e69b4ad`. |
| Version control (P0 snapshot) | The P0 workspace snapshot was recorded as **not a git repository**; the live 2026-12-25 checkout is now git-backed at baseline commit `b2fa8feece617902f5e3ffd6a5942ce636bbaf27`. |
| Proposal file | P0 project proposal (internal design brief) was present and reconciled with this package. |

No source, test, benchmark, legacy, paper, or release-draft file was modified for P0.

### 1.2 Existing component audit and v3 disposition

| Existing component | Actual 2.0 role | v3 disposition | Gap / required action |
|---|---|---|---|
| `core/contracts.py` | `StrictModel`, IDs, provenance, evidence, turns, `AgentRequest/AgentResponse`, usage. | **Reuse primitives; add v3 contract models separately.** | 2.0 request has `request_id`, task text, payload, trace; it lacks workflow/run/step IDs, deadline/budget, output contract, permitted state/action scope, and status/result contract required by I3. |
| `core/agent.py` | `BaseAgent` base with identity/version/capabilities/output model; `execute(request, context)`. | **Adapt as legacy agent interface; new capability agent contract for v3.** | `AgentContext` currently carries full session/learners/group/evidence snapshots and exposes concrete models; v3 agents receive immutable scoped views and typed task contracts, not broad state. |
| `core/registry.py` | In-memory registration and role lookup; descriptor has roles/input/output model names. | **Keep for 2.0; add capability discovery/registry in `coordination/`.** | No contract versions, permission/scope requirements, side-effect classes, compatibility matching, or fail-closed ambiguity rules beyond exact role match. |
| `core/state.py`, `core/state_updates.py` | Typed immutable `SessionState`, `LearnerState`, `GroupState`, provenance-bearing values, observed vs inferred separation. | **Reuse state concepts for RAR/domain adapters; new scoped v3 state models.** | No revision field, state scope permissions, workflow/task/environment/knowledge scopes, context views, or atomic journal linkage. |
| `core/store.py` | `SessionStore` protocol + locked `InMemorySessionStore`; defensive copies; delete/erase helpers. | **Keep untouched for `AMXFL()`; wrap/adapt behind v3 storage ports.** | Snapshots only; no optimistic concurrency revision, event journal, checkpoints, content-store separation, or reconstructability. Erase mutates snapshots in place. |
| `core/events.py` | Typed in-memory async pub/sub with explicit failure reports. | **Reuse pattern for observers; add append-only journal and v3 lifecycle/handoff events.** | Not persisted, not ordered across runs, no causal/correlation IDs beyond trace/session, no replay or delivery guarantees. |
| `orchestration/engine.py` | Deterministic single-turn RAR pipeline: assess → policy → generate → validate → deliver; per-session lock; store/event/trace writes. | **Reference for supervisor/recovery behavior, not a v3 coordinator implementation.** | Hard-coded single-turn RAR flow; imports concrete RAR/evaluator/equity types and RAR `SituationAssessment`; no workflow lifecycle, protocols, task contracts, capability discovery, reservations, journals, or cancellation; writes state directly from the engine. |
| `orchestration/execution.py`, `recovery.py` | Bounded agent call with timeout; typed error envelope; deterministic retry/repair/fallback. | **Reuse concepts; v3 supervisor adds attempt IDs, idempotency, budgets, cancellation propagation, journaling, and replay.** | No durable attempt record, idempotency key, deadline propagation, stall/cancellation cleanup, or distinction between side-effecting and safe retries. |
| `policies/engine.py`, `rules.py`, `interventions.py`, `catalog/rar_v1.yaml` | Static RAR intervention policy with allow/deny/no-intervention, fallbacks, catalog validation/hash. | **Preserve as 2.0 policy and RAR extension; add versioned layered policy subsystem in P3.** | Single static layer tied to RAR intervention catalog; no contextual/adaptive policy artifacts, uncertainty, alternatives, decision-record explanation, or promotion/rollback. |
| `validation/*` | Fail-closed deterministic response checks (leakage, grounding, target, constraints, intent). | **Reuse checks via RAR extension/adapters; add contract/handoff/schema/scope validation in v3.** | Validation is response-text-centric and depends on RAR request/assessment shapes; no generic task-contract or state-proposal validation. |
| `observability/tracing.py` | `DecisionTrace` per turn with step hashes, versions, config hash, in-memory/JSONL sinks. | **Keep schema/sinks for 2.0; add run/handoff journal and trace correlation for v3.** | Single-turn trace, no causal run/step/attempt graph, no durable lifecycle history, no replay manifest, no handoff spans. |
| `knowledge/*` | Retrieval contracts, sources, strategies, evaluation. | **Retain; wrap behind v3 knowledge-service interface.** | Useful implementation; needs context assembly/provenance integration and stable version manifests. |
| `agents/*` | RAR moderator/tutor/equity/evaluator and prompt helpers. | **Retain as RAR domain package input for P4; core must not import them.** | Existing core orchestration imports some domain types; v3 adapter/package boundary must remove that coupling from new core paths. |
| `governance/*` | Token auth, consent/scopes, redaction, retention, export/erase, content-minimized audit. | **Retain and bridge into v3 policy/context/state journal.** | Needs principal/scope mapping to task contracts, context redaction hooks, and journal/content-store erasure semantics (tombstones). |
| `integration/webxr.py` | Transport-agnostic WebXR gateway/adapter with join/chat/leave/ping. | **Retain as an adapter; later implement v3 environment-adapter port.** | Adapter currently calls the 2.0 `AMXFL` facade; no generic v3 adapter contract or second adapter yet. |
| `providers/*` | Provider-neutral model contracts, deterministic fake provider, OpenAI-compatible HTTP adapter. | **Reuse.** | Add per-run budget/usage ledger and recorded output references for replay; no provider calls in P1/P2 core tests. |
| `evaluation/*` | Deterministic v2/v3 benchmark/statistics/re-judge tooling; frozen output trees. | **Preserve untouched; create separate v3 evaluation suite later.** | Do not alter v1/v2/v3 calculations or artifacts; new E0–E4/fault/ablation code writes new versioned paths only. |
| `tests/` | 133 unit/contract/integration/baseline-integrity tests. | **Freeze as regression suite; add `tests/v3/`.** | Existing tests must keep passing unchanged; add compatibility checks that `AMXFL()` imports and behavior are unchanged. |
| `pyproject.toml` | Package metadata (`version 0.1.0`, Pydantic/PyYAML core, optional HTTP/dev). | **Keep for now; version bump only at release/ADR.** | Package version does not match README's "2.0" naming; later resolved at release (package `3.0.0`, release archive `3.1.0`). |

### 1.3 Key findings that shape the migration

1. The 2.0 codebase is a strong deterministic baseline (133 tests, fail-closed
   validation, provenance-aware typed state, governance), but the v3 coordination
   contract/lifecycle layer does not exist.
2. 2.0's orchestration is a **single-turn RAR pipeline**, not a general workflow runtime;
   it directly imports RAR/equity/evaluator types, so v3 must not simply rename it as a
   domain-neutral coordinator.
3. 2.0 state is snapshot-only with in-memory events; evidence provenance is partial and
   there is no replay/checkpoint or optimistic concurrency.
4. Existing governance/erasure behavior must be reconciled with append-only history
   before journal persistence is introduced.
5. The workspace has no git history. P1 needs either an initialized git repo with a
   baseline commit/tag or a documented archive+manifest procedure.

---

## 2. Migration principles

- **Add, adapt, then retire explicitly.** Do not rewrite 2.0 modules in place. New v3
  packages are added alongside existing ones; compatibility adapters bridge validated
  2.0 capabilities. Removal happens only after P4/P5 evidence and an ADR.
- **Preserve default behavior.** `AMXFL()` and `AMXFLSession.process(...)` remain
  provider-free, deterministic, and covered by the existing 133 tests. Frozen
  `benchmarks/v1`–`v3`, `legacy/`, and `paper/` are not modified.
- **No big-bang package reshuffle.** Do not create every directory in the proposal's
  illustrative tree. Create only P1/P2 modules justified below; defer P3/P4 directories
  until their milestones.
- **Contracts before implementations.** Define and test Pydantic contracts and protocols
  before wiring adapters or providers.
- **Mock agents first.** No LLM/network dependency in P1 or P2 exits. Real RAR/model
  wiring starts after deterministic invariants and replay pass.
- **One new capability, one testable interface.** Every v3 capability gets a versioned
  descriptor/contract and contract tests independent of domain packages (I6).

---

## 3. Incremental target layout for P1–P2

Working names for approval; final class names are fixed by P1 contract review.

```text
src/amxfl/
  coordination/
    __init__.py
    descriptors.py       # CapabilityDescriptor, contract version refs, permissions
    contracts.py         # TaskContract, HandoffRecord, AgentResult, ConflictResolution
    discovery.py         # capability matching, ambiguity/absence fail-closed
    validation.py        # pre-dispatch / post-return handoff validation
    protocols.py         # sequential, parallel, review_verification, conditional_escalation
    manager.py           # Coordination Manager over workflow steps, delegation boundary
    traces.py            # coordination/handoff trace records (or in observability)
  runtime/
    __init__.py
    lifecycle.py         # run/task states, transition table, invalid-transition errors
    supervisor.py        # bounded execution, timeout/cancel, recovery, containment
    execution.py         # ExecutionBackend port + local in-process async backend
    journal.py           # RunJournal/EventRecord, append/replay/checkpoint interfaces
    checkpoints.py       # checkpoint models and resume logic
    replay.py            # deterministic control replay driver, run manifest
    faults.py            # deterministic fault injector/hooks (test adapter)
  state/
    __init__.py
    models.py            # scope IDs, revisions, state envelopes, proposals
    manager.py           # sole commit authority, revision/scope checks, journal append
    views.py             # immutable scoped ContextView / access-grant enforcement
    memory.py            # in-memory/local adapters for P1/P2 ports
  policies/              # existing package; P3 adds versioned layers alongside 2.0 modules
  context/               # P3: context assembler, provenance, knowledge-service wrappers
  testing/               # optional tiny public helpers only if useful for examples; otherwise tests/v3/support
```

Rules for this layout:

- `coordination/` and `runtime/` do not import `amxfl.agents.*`,
  `amxfl.integration.WebXR*`, or RAR-specific policy classes.
- `state/` may reuse `StrictModel`, `new_id`, `utcnow`, `Provenance`, and canonical hashing
  from `core`/`observability`; it does not depend on the 2.0 `SessionStore` API.
- 2.0 `AMXFL` remains the default facade. A v3 opt-in facade (working name
  `AMXFLRuntime` or `CoordinatedRuntime`, final name in P1) is added only when P2
  integration makes it usable; it is exported alongside, not instead of, `AMXFL`.
- P1/P2 ports have in-memory/local implementations. No queue, external workflow engine,
  vector DB, or network dependency.

---

## 4. Architecture Decision Records (P0 deliverable)

Create short ADRs under `docs/v3/adr/` before P1 code:

| ADR | Decision to record |
|---|---|
| `0001-coordination-model.md` | Centralized coordinator with single-level bounded delegation in P1/P2; no recursive hierarchy; four protocols; no unrestricted agent chatter. |
| `0002-state-model.md` | Hybrid typed/scoped snapshots + append-only journal + scoped views; sole State Manager commit; optimistic revision checks; content/tombstone erasure separation. |
| `0003-execution-model.md` | In-process async runtime with durable-ready journal/checkpoint port; deterministic clock/fault injection; cross-process backend deferred. |
| `0004-compatibility-and-versioning.md` | Preserve `AMXFL()`, frozen benchmarks/legacy, existing test suite; additive packages; versioning policy for contracts/policies/workflows. |
| `0005-contract-validation.md` | Normative TaskContract fields, pre/post validation rules, capability permissions, bounded delegation narrowing. |
| `0006-policy-layering.md` | Static/contextual/adaptive hierarchy, fail-closed behavior, decision-record explanation authority, adaptation promotion/rollback. |
| `0007-context-and-provenance.md` | Immutable scoped context views, redaction, evidence refs, content-minimized traces/journals. |
| `0008-test-harness-and-replay.md` | Deterministic mock agents, fake clock, fault injector, replay modes, manifest fields. |
| `0009-experiments.md` | Proposal-aligned E0–E4 definitions, S1/S2/S3 suites, primary metrics, reporting/negative results. |
| `0010-baseline-and-release.md` | Git/archive baseline decision, checksum verification gate, release versioning. |

P0 is not closed until these ADRs are accepted (or explicitly waived with rationale).

---

## 5. Deterministic mock-agent test harness (must precede real providers)

Location: `tests/v3/support/` (test-only, not a runtime dependency). Build in this order:

1. **Deterministic runtime helpers:** injectable ID factory, fake monotonic clock,
   deterministic seed, canonical JSON/hash helpers (reuse `canonical_hash` where
   compatible).
2. **Scripted capability agents:** configurable capabilities, contract versions,
   permissions, and scripted results per attempt; examples:
   - `ScriptedAgent` (normal output, configurable latency/tokens),
   - `SlowAgent` (timeout/deadline),
   - `MalformedAgent` (schema/status errors),
   - `ConflictAgent` (incompatible parallel conclusions),
   - `ScopeEscalationAgent` (attempts forbidden capability/state/action),
   - `ReviewerAgent` (accept/revise/reject cycles),
   - `CrashAgent` / fault hooks at boundaries,
   - ambiguous/duplicate capability registrations.
3. **Fault injector:** schedule by `(seed, event index/target)` with explicit hooks:
   before/after dispatch, after agent result, before/after state commit, journal append,
   checkpoint write, delivery, cancellation, duplicate/out-of-order delivery.
4. **Scenario runner and assertions:** execute a workflow with mock agents and assert
   terminal status, lifecycle sequence, handoff validity, state revisions, journal
   records, recovery actions, forbidden transitions, and normalized replay equality.
5. **S1 scenario catalog:** one or more parameterized scenarios for each fault class in
   `03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md` §5, with expected outcomes written in the
   test data, not hard-coded only in assertions.

No test in P1/P2 may call a real provider or network. Existing `FakeProvider` may be
reused only as an extra unit-level fixture, not as a substitute for capability-level
fault injection.

---

## 6. P0–P2 work plan and exit gates

### P0 — Architecture and baseline

**Deliverables**

- Approved `02_ARCHITECTURE_SPEC.md`, `03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md`, and this
  migration plan, reconciled against the now-present proposal file.
- Approved bake-off recommendation and ADR-0001 through ADR-0010.
- Frozen 2.0 regression baseline record: existing 133 tests, checksum verification, and
  archive/commit identifier.
- Confirmed S1 scenario catalog and 2.0 → v3 module-boundary rules.
- Decision on git initialization or archive-only baseline.

**Exit criteria**

- All P0 docs reviewed and no unresolved contradiction with the proposal.
- Baseline commands reproduce (133 tests pass; all four manifests verify).
- ADRs accepted; P1 file ownership/module boundaries approved.

### P1 — Capability and coordination

**Implementation order**

1. `coordination/descriptors.py`, `contracts.py`, `discovery.py`, `validation.py` with
   strict Pydantic models and unit tests.
2. Deterministic mock-agent harness (`tests/v3/support/`).
3. `coordination/protocols.py` and `manager.py` for the four protocols, conflict policy,
   bounded delegation contract (single level), handoff records, and coordination trace
   emitter.
4. Minimal `state/views.py`/`state/models.py` read-view interface for scoped context
   (write/journal integration may be completed in P2), with type/interface tests proving
   agents cannot mutate state.
5. Contract tests: external mock capability registered without core edits; missing/
   ambiguous capability fails closed; invalid handoff pre/post validation; all four
   protocols; simultaneous conflicting results; deterministic duplicate suppression at
   handoff/envelope layer.

**Exit criteria**

- Multiple deterministic mock agents run sequential, parallel, review-verification, and
  conditional-escalation workflows through public interfaces.
- Every handoff has all required contract fields and passes validation; malformed/invalid
  handoffs never transition; out-of-scope permission/capability requests are rejected.
- All four protocols produce complete coordination traces and deterministic outcomes for
  repeated runs.
- Tests for I1, I2, I3, I4 (protocol-level lifecycle), and I6 pass; existing 133 tests pass.
- No network/provider dependency.

### P2 — Runtime and execution governance

**Implementation order**

1. `state/models.py`, `state/manager.py`, `state/views.py`, `state/memory.py`: revisioned
   scoped snapshots, sole commit path, optimistic concurrency, scoped immutable views,
   atomic snapshot+journal append behavior, snapshot rebuild consistency check.
2. `runtime/lifecycle.py`: run/task state machines, transition table, invalid-transition
   errors, lifecycle event schema.
3. `runtime/journal.py`, `checkpoints.py`: append-only run/state journal, content-
   minimized payloads/hashes, checkpoint models, resume logic, idempotent deduplication.
4. `runtime/execution.py`, `supervisor.py`: local async backend port, per-attempt
   deadlines/budgets, cancellation propagation, late-result rejection, bounded recovery,
   failure containment, action-broker authorization/allow-list.
5. `runtime/faults.py`, `replay.py`: deterministic injector + replayer; run manifest with
   versions/config hashes/seed/clock/fault schedule/recorded agent results.
6. Fault suite: every class in the research plan's §5 (timeout, malformed, invalid
   handoff, conflict, duplicate/out-of-order, missing/stale context, permission/scope
   escalation, revision conflict, provider failure via stub, crash/restart at boundaries,
   journal/checkpoint failure, cancellation/late result, budget/deadline, policy invalid/
   missing, review nontermination, capability ambiguity, redaction/scope leak).
7. Compatibility gate: run full existing test suite unchanged; verify default `AMXFL()`
   import/usage and frozen checksum tests.

**Exit criteria**

- Every injected fault yields the pre-declared safe terminal status/recovery, with no
  unauthorized output delivered, no duplicate state commit/action, and no lost/corrupt
  state; failed transitions leave snapshots and journal consistent.
- Restart from checkpoint resumes without re-running recorded completed tasks or
  duplicating side effects; non-idempotent unknown outcomes go to explicit reconciliation/
  `HELD`.
- Deterministic control replay matches lifecycle, handoffs, policy decisions, and state
  revisions across the S1 suite (defined normalization only).
- All six invariant test families have passing runtime enforcement tests for P1/P2 scope
  (adaptive-policy explanation tests arrive in P3); snapshot rebuild consistency passes.
- Existing 133 tests and frozen manifest checks still pass; no new runtime dependency for
  core/P1/P2 tests.

---

## 7. Later milestones (guardrails only)

- **P3:** add versioned static/contextual/adaptive policies with deterministic explanation,
  uncertainty-aware hold/escalate, context assembler, evidence provenance, adaptation
  promotion/rollback; no self-modifying runtime policy.
- **P4:** migrate RAR agents to capability contracts/workflows in a domain package;
  integrate knowledge services; wrap WebXR gateway as adapter; add a second non-WebXR
  adapter that passes the same contract suite with no core edits (RAR remains flagship,
  not a core dependency).
- **P5:** implement E0–E4 comparative runs, fault/ablation benchmarks, profiling, docs,
  reproducible release artifacts, and manuscript aligned to measured evidence; preserve
  all frozen historical evidence and report negative results.

---

## 8. Risks and controls

| Risk | Control |
|---|---|
| Overengineering / directory sprawl | Only create modules justified by P1/P2 scenarios; defer P3/P4 layouts; reject unused abstractions in review. |
| RAR coupling leaks into v3 core | Dependency-boundary test; core v3 modules must import no domain agents/adapters; RAR lives in extension package. |
| 2.0 regression | Existing 133 tests and manifest checks run every milestone; `AMXFL()` unchanged; additive APIs only. |
| Privacy conflict with immutable journal | Content-minimized journal hashes/metadata + governed content store + tombstone erasure; governance tests in P2/P3. |
| Durable execution scope creep | One local backend in P1/P2; cross-process backend only by ADR after a concrete need; conformance suite shared. |
| Mock tests give false confidence | P5 adds small controlled model-backed and RAR suites; claims explicitly limit generalization; property/state-machine checks supplement examples. |
| Missing git baseline | Decide in P0: initialize git with baseline commit/tag or record archive+manifest as baseline before P1 edits. |
| Research overclaiming | Literature review validates gap; E0–E4 definitions/held-constant controls; ablations include negative outcomes; no human-learning claim. |

---

## 9. Required inputs / decisions before execution

**Now present:** the P0 project proposal; all frozen evaluation trees and 2.0
sources; verified baseline archive.

**Still needed or decided in P0:**

1. **Git baseline decision:** initialize a repository and commit the current state as the
   P0/2.0 baseline, or formally continue with archive + checksum manifests. This blocks
   traceable P1 changes if unresolved.
2. **Approval of bake-off recommendations** (centralized coordinator + single-level bounded
   delegation; hybrid typed/scoped state + journal; in-process async with durable-ready
   checkpoint port).
3. **Approval of ADR set and P1 scope** (mock agents only; no real providers; no
   cross-process backend; no recursive delegation).
4. If the proposal references any external artifacts not in this workspace (beyond the
   present file and frozen trees), provide them before P0 sign-off; none are currently
   required by this plan.
