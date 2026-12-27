# AMX-FL 3.0 — Architecture Bake-Off

**Status:** Reference design record (recommendations approved 2026-12-17)  
**Date:** 2026-12-17  
**Governing proposal:** P0 project proposal (internal design brief, not included in this publication)  
**Out of scope:** Implementing any option. P1 starts only after the recommendation and ADRs are approved.

---

## 1. Evaluation method

Each subsystem is assessed against the 3.0 requirements rather than generic framework
features:

- **Complexity:** new concepts, code paths, configuration, and operational burden.
- **Reliability:** behavior under malformed output, timeouts, duplicate delivery, and
  partial failure.
- **Replayability:** ability to reproduce a run's control decisions exactly from recorded
  inputs, versions, and events.
- **Failure containment:** ability to keep one failing agent, step, or process from
  corrupting state or triggering unapproved actions.
- **Invariant fit:** direct support for the six non-negotiable invariants in the
  proposal.
- **Migration path:** how cleanly existing AMX-FL 2.0 code and tests can be preserved.

Scores use **High / Medium / Low** where, for complexity and overhead, **Low is better**.
A high score on reliability means fewer failure modes, not extra features.

The recommendation assumes the proposal's explicit exclusions: no unrestricted
agent-to-agent conversation in the initial implementation, no full platform rewrite, and
no forced distributed infrastructure in the first release.

---

## 2. Subsystem A — Coordination architecture

### 2.1 Options

- **A1. Centralized coordinator:** one deterministic coordinator owns workflow
  lifecycle, delegates each step to one or more agents, validates handoffs, resolves
  conflicts from declared rules, and commits outcomes. Agents are leaf workers and never
  call each other.
- **A2. Hierarchical coordination:** a top coordinator delegates a goal to sub-coordinators,
  which may decompose further and coordinate their own agents. Control and state are
  distributed across levels.
- **A3. Hybrid bounded delegation:** a single top-level coordinator remains the sole owner
  of lifecycle and state, but may dispatch a **predeclared, bounded subworkflow** to one
  sub-coordinator under an explicit contract, scope, budget, and single delegation level.
  The sub-coordinator may only execute the declared steps through the same validated
  handoff path; it cannot create agents, alter policies, mutate framework state, or
  recursively delegate by default.

### 2.2 Trade-off matrix

| Criterion | A1 Centralized | A2 Hierarchical | A3 Hybrid bounded delegation |
|---|---|---|---|
| **Complexity** | Low–medium: one coordinator, one lifecycle state machine, one handoff path. | High: nested lifecycle, authority propagation, budget/scope inheritance, recursive failure and cancellation semantics. | Medium: A1 plus one explicit subworkflow contract and delegation record; recursion prohibited unless separately approved. |
| **Reliability** | High: single decision point; deterministic ordering; conflicts resolved by declared policy. | Medium–low: conflicts and partial failures can arise at multiple levels; sub-coordinators may make inconsistent assumptions. | High if the sub-coordinator executes the same contracts and permissions; medium if scope/budget inheritance is incomplete. |
| **Replayability** | High: one ordered coordination trace and one state transition history. | Medium–low: nested traces must be causally linked and merged; replay order across levels is harder to prove. | High: delegation is an explicit contract and event boundary; nested attempts are linked to one parent trace. |
| **Failure containment** | High: a failed step is isolated and handled by the supervisor; no peer-to-peer escalation. | Lower: failures can cascade upward/downward, and a sub-coordinator may retry or delegate outside the parent's intent. | High when subworkflow scope, deadline, and retry budget are enforced structurally; otherwise close to A2. |
| **Invariant fit** | Strong: one owner of state and permissions; every handoff already validated. | Weak without substantial extra machinery: delegation creates additional principals needing permission, state, and audit enforcement. | Strong if the sub-coordinator is not a state owner and every internal handoff remains contract-validated and recorded under the parent run. |
| **Supports composite work** | Medium: a coordinator can still run sequential/parallel/review/escalation protocols directly. | High, but generality is bought with recursive complexity. | High for one bounded composite task (for example, an independent review panel) without recursive autonomy. |
| **Migration from 2.0** | Direct: 2.0's `OrchestrationEngine` is already a single-turn centralized owner. | Large rewrite of engine and agent boundaries. | Incremental: build A1 first, then add one explicit delegation primitive. |
| **Fit to "no unrestricted agent chatter"** | Yes. | Risky: sub-coordinators become autonomous communication hubs. | Yes if delegation is task-scoped and non-recursive. |

### 2.3 Recommendation

**Adopt A3 as the target architecture, implemented as A1 first with a single-level
bounded-delegation extension.**

This is deliberately narrower than the proposal's general "hybrid" option:

1. The top-level coordinator is the **only lifecycle and state owner**. It owns workflow
   definitions, step transitions, policy evaluation, state commits, and final delivery.
2. Allowed coordination protocols are the four declared in the proposal:
   sequential delegation, parallel execution with an aggregator, review and verification,
   and conditional escalation. They are workflow definitions executed by the coordinator,
   not agent-created conversations.
3. A delegated subworkflow is an **explicit contract**, not a hierarchical agent. It has
   one parent `workflow_run_id`, a fixed step graph, inherited deadline and budget,
   narrowed (never widened) permissions and state scopes, and a declared output contract.
   At most one delegation level exists in P1/P2; deeper nesting requires a new ADR.
4. A sub-coordinator is an execution helper inside the same runtime. Every handoff it
   performs must pass the same contract validator and be recorded in the parent run's
   coordination trace. It cannot write state, call unlisted capabilities, or change
   policy.

**Why not A1 alone?** A1 can express all four initial protocols and is the right P1
implementation. However, complex workflows eventually need a reusable composite step
(such as a review panel that is itself a bounded workflow). Making that an explicit,
single-level delegation contract avoids turning a reusable workflow into hard-coded
coordinator branches later. The extension is small because it reuses the same handoff
validator and trace.

**Why reject A2 now?** Recursive hierarchy multiplies lifecycle ownership, permission
propagation, budget accounting, and failure semantics before any experiment demonstrates
that recursion is needed. It conflicts with the "more agents is not automatically
better" assumption and weakens containment and replay.

### 2.4 Revisit triggers

Reconsider deeper delegation only if a concrete P4/P5 workflow cannot be expressed with
the four protocols plus one bounded subworkflow, and only after an ADR records the
permission, budget, and replay model.

---

## 3. Subsystem B — State architecture

### 3.1 Options

- **B1. Unified state manager:** one typed state service owns all state scopes and returns
  current snapshots. Events and traces may be logged separately as observability data.
- **B2. Event-sourced architecture:** append-only events are the sole source of truth;
  all current state and context views are derived projections, rebuilt by replaying
  events.
- **B3. Hybrid typed/scoped state:** typed, versioned authoritative snapshots are committed
  by one state manager together with an append-only ordered event journal. Scoped
  read-only projections are built for each task/agent. Snapshots accelerate reads;
  the journal provides audit, provenance, replay, and rebuild/checkpoint capability.

### 3.2 Trade-off matrix

| Criterion | B1 Unified manager | B2 Event-sourced | B3 Hybrid typed/scoped |
|---|---|---|---|
| **Complexity** | Low: one store and one write path. | High: event schema evolution, projection rebuilds, eventual consistency, snapshot/compaction, replay migrations, and privacy handling. | Medium: one typed write path plus one journal and projection builder; no requirement to derive every read from full history. |
| **Reliability** | Medium: current state is coherent, but history and causal reconstruction are incomplete unless logging is added ad hoc. | High in principle if events are correct, but a projection bug can corrupt every read and must be rebuilt; ordering/idempotency are critical. | High: current state is validated directly; the journal makes transitions reconstructable and conflicts detectable with revisions. |
| **Replayability** | Low–medium: traces record hashes and steps but not enough committed state history to reconstruct every decision. | High: by construction, if event schema and code versions are recorded and replay is deterministic. | High for control/audit replay when the journal records transitions, policy versions, contract hashes, and inputs; deterministic model replay still requires recorded agent outputs. |
| **Failure containment** | Medium: a bad write can overwrite good state without an auditable prior version. | Medium–high if writes are event-validated; but a bad event pollutes derived state and rebuilds are costly. | High: commits validate expected revision, scope, and schema; rejected proposals do not alter snapshots; journal preserves prior transitions. |
| **Scoped access** | Possible at the API edge, but one shared snapshot tends toward excessive context exposure. | Projections can be scoped, but they become another derived surface to secure and version. | Natural: projections are explicit read contracts over snapshots plus selected evidence; agents never receive the store. |
| **Privacy / erasure** | Depends on store deletion; separate logs can leak copies. | Hard: immutable event history conflicts with learner erasure unless content is stored separately and tombstoned. | Manageable with a content-store separation: journal holds content-minimized metadata/hashes/tombstones; governed content store supports retention and erasure. |
| **Migration from 2.0** | Easiest: `InMemorySessionStore` and typed state already exist. | Hard: all stores and engine writes must become event commands and projections. | Moderate: keep typed models, add revisioned state manager, journal, and scoped projections behind new interfaces. |
| **Evidence provenance** | Partial: provenance fields exist on values, but history of changes is missing. | Strong. | Strong: every committed proposal records actor, evidence refs, policy decision, and input state revision. |

### 3.3 Recommendation

**Adopt B3: hybrid typed/scoped state.**

Concrete rules:

1. **Authoritative state:** immutable typed snapshots per scope
   (`framework_run`, `session`, `environment`, `learner`, `group`, `task`, `agent_run`,
   `knowledge`) with explicit `schema_version` and monotonically increasing `revision`.
2. **Single write path:** only the state manager commits a `StateChangeProposal` after
   validating actor, permitted scope, schema, expected revision, provenance, and policy
   authorization. Agents can only **propose** changes; in P1/P2, the coordinator itself
   generates proposals from validated agent outputs.
3. **Atomic journal:** each committed transition writes a content-minimized event with
   `seq`, `run_id`, `task_id`, `from_revision`, `to_revision`, `cause_event_id`,
   `policy_version`, `payload_hash`, and provenance references. The snapshot update and
   journal append must be atomic in the storage adapter (or explicitly fail closed if the
   adapter cannot provide that guarantee).
4. **Read models:** `ContextView` objects are immutable, task-scoped, versioned, and
   redacted. An agent receives only fields allowed by its task contract; it never holds a
   reference to the store.
5. **Hybrid, not dual truth:** snapshots are the authoritative current view for execution;
   the journal is the authoritative history for audit/replay/rebuild. A consistency check
   must be able to rebuild a snapshot from a checkpoint plus journal tail and compare
   revisions/hashes.
6. **Privacy separation:** journal payloads store hashes/metadata, not raw learner text or
   secrets. Raw content remains in governed storage so retention and erasure can operate
   without rewriting audit history; erasure records a tombstone event.

**Why not full event sourcing now?** It adds projection consistency, replay migration,
and privacy-erasure complexity before the project has an event taxonomy stable enough to
pay that cost. B3 delivers the replay and audit properties the research plan needs while
keeping current state direct and testable.

**Why not B1 alone?** It cannot substantiate the proposal's workflow-history,
adaptive-policy explanation, deterministic-replay, or state-consistency claims. Separate
best-effort logs would duplicate the write path and drift from state.

---

## 4. Subsystem C — Execution architecture

### 4.1 Options

- **C1. In-process async execution:** the coordinator, supervisor, agents, and state live
  in one Python process; lifecycle is driven by `asyncio`; a crash loses in-flight work.
- **C2. Durable cross-process workflows:** runs are persisted by an external workflow
  engine or worker infrastructure; steps are dispatched through queues; leases,
  retries, and timers survive process failure.
- **C3. Hybrid durable-ready runtime:** a single runtime contract supports an in-process
  async executor now with a persistent run journal and checkpoints after every transition.
  Restart recovery resumes a run from its last committed checkpoint using the same
  coordinator and replay path. A cross-process queue/worker backend can later implement
  the same backend port without changing coordination or state semantics.

### 4.2 Trade-off matrix

| Criterion | C1 In-process async | C2 Durable cross-process | C3 Hybrid durable-ready |
|---|---|---|---|
| **Complexity** | Low: current 2.0 style; fastest to test. | High: external engine/dependency, queues, leases, outbox, clock/scheduling, deployment, and distributed tracing. | Medium: lifecycle and journal interfaces are designed up front; one local backend in P1/P2; no queue infrastructure required yet. |
| **Reliability** | Medium: timeouts/cancellation work inside a process, but a crash loses in-flight tasks and intermediate state. | High: survives process/node crashes and scales across workers. | High for single-process crash/restart recovery when the journal is persistent; multi-process concurrency is deferred. |
| **Replayability** | Medium: deterministic in a live process if mocks/fakes are used; no durable checkpoint to resume/replay from. | High in mature engines, but non-deterministic side effects, retries, and lease timing must be recorded carefully. | High: checkpoints and ordered journal define exact resume points; replay uses recorded outputs and deterministic clock/seed. |
| **Failure containment** | Medium: `asyncio.wait_for` and per-session locks contain timeouts, but process faults terminate the run. | High when designed well, but retries/duplicate delivery can cause repeated side effects unless idempotency is enforced end to end. | High: supervisor bounds attempts, cancellation, and budgets; idempotency keys and journal records prevent duplicate commits on resume. |
| **Operational overhead** | Low. | High: infrastructure, monitoring, worker deployment, schema upgrades. | Low now; grows only when a durable backend is added. |
| **Backwards compatibility** | Direct continuation of 2.0's async engine. | Requires re-architecting invocation and state around an external engine. | Keeps async invocation while adding journal/checkpoint seams; 2.0 remains untouched behind `AMXFL()`. |
| **P1/P2 testability** | High for unit tests, weak for crash recovery. | Low–medium: tests need engine/queue infrastructure or simulators. | High: deterministic mock backend and fault injector can simulate checkpoints, crashes, and restarts in-process. |

### 4.3 Recommendation

**Adopt C3: in-process async execution with a durable-ready run journal and checkpoints.**

Concrete rules:

1. **One execution contract:** `ExecutionBackend` (or equivalent) owns start/resume,
   step dispatch, cancellation, and clock/deadline access. The coordinator and supervisor
   depend on this contract, not on a queue or vendor SDK.
2. **P1/P2 implementation:** a local async backend plus an in-memory or file-backed
   `RunJournal`/`CheckpointStore`. No Redis, Celery, Temporal, Kafka, or additional
   service dependency.
3. **Checkpoint boundaries:** persist after every lifecycle transition and validated
   handoff: run created, step ready, dispatched (with idempotency key), agent result
   recorded, validation result recorded, state commit, terminal outcome.
4. **Resume semantics:** on restart, load the last checkpoint, rebuild in-flight steps as
   interrupted, and either resume from the next deterministic boundary or fail them
   according to policy. Any step with an external side effect must be idempotent or
   recorded as "effect unknown" and surfaced for reconciliation, never silently retried.
5. **Replay distinction:** record version/config hashes, seeds, deterministic clock,
   policy decisions, contract inputs/outputs, and injected faults. Replay of control logic
   uses recorded agent outputs (no model call). Re-running stochastic agents is a separate
   "re-execution" mode and must not be labeled deterministic replay.
6. **External backend later:** add a cross-process backend only when a concrete P4/P5
   requirement (multi-worker scale or long-lived human-in-the-loop waits) justifies it.
   The durable backend must pass the same fault and replay conformance suite.

**Why not fully in-process C1?** It cannot provide crash recovery, a durable execution
history, or checkpointed replay, which the proposal identifies as core runtime
reliability properties.

**Why not C2 now?** It adds distributed-systems failure modes and operational
dependencies before the coordination and state semantics are validated. The proposal
explicitly favors in-process implementations initially and transport/storage-independent
contracts.

---

## 5. Integrated decision

| Subsystem | Selected option | First implementation slice | Deferred extension |
|---|---|---|---|
| Coordination | Hybrid bounded delegation, with centralized coordinator as substrate | P1: centralized coordinator, four protocols, single-level delegation contract defined but subworkflow execution may be minimal | Deeper delegation only by ADR after concrete need |
| State | Hybrid typed/scoped state | P1: typed contracts, revisioned snapshots, scoped `ContextView`, journal interface; P2: journal/state manager integration and replay checks | Alternative storage backends, distributed projection stores |
| Execution | Hybrid durable-ready | P1/P2: local async backend, run journal, checkpoints, deterministic clock, fault injection, resume/replay | Cross-process queue/worker backend behind the same port |

These choices reinforce one another:

- The centralized state owner and coordinator preserve the invariant boundary while
  bounded delegation adds composite workflows without recursive autonomy.
- Hybrid state supplies the revisions and journal entries the execution layer needs for
  checkpoint/resume and conflict detection.
- Deterministic in-process execution allows P1/P2 to test coordination and state
  invariants with mock agents before any model or infrastructure volatility is introduced.

## 6. Architecture Decision Records to create in P0

| ADR | Decision |
|---|---|
| ADR-001 | Coordination: centralized coordinator with single-level bounded delegation; no recursive hierarchy in P1/P2. |
| ADR-002 | State: hybrid typed/scoped snapshots + append-only journal + scoped read models. |
| ADR-003 | Execution: in-process async runtime with durable-ready journal/checkpoint port. |
| ADR-004 | Backwards compatibility: preserve `AMXFL()` and frozen artifacts; add v3 modules and facade incrementally. |
| ADR-005 | Policy layering: static, contextual, adaptive selection with versioned explanations and no permission invention. |
| ADR-006 | Context and provenance: immutable scoped views, evidence refs, content-minimized audit records. |
| ADR-007 | Test harness: deterministic mock agents, fake clock, fault injector, and replay seeded before real providers. |
| ADR-008 | Experiments: proposal-aligned E0–E4 configurations and controlled ablations. |

## 7. Approval checks before P1

1. Confirm that "hybrid bounded delegation" is limited to one delegation level in P1/P2.
2. Confirm that journal payloads are content-minimized and privacy erasure uses tombstones
   plus governed content deletion.
3. Confirm that a cross-process backend is out of scope until a concrete P4/P5 need and
   that P2 exit tests include simulated restart/checkpoint recovery.
4. Confirm that no new runtime dependency is required for P1/P2 beyond the existing
   Python/Pydantic/PyYAML stack for core tests.
