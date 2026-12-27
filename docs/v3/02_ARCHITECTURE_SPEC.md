# AMX-FL 3.0 — Architecture Specification

**Status:** Reference architecture specification  
**Date:** 2026-12-17  
**Governing proposal:** P0 project proposal (internal design brief, not included in this publication)  
**Bake-off decisions:** `docs/v3/01_ARCHITECTURE_BAKE_OFF.md`  
**Default compatibility target:** existing `AMXFL()` behavior and all frozen 2.0 artifacts

---

## 1. Purpose and scope

AMX-FL 3.0 is a modular, policy-governed framework and controlled runtime for coordinating
heterogeneous AI agents in stateful interactive environments. Its reference application is
RAR-powered collaborative and immersive learning, but RAR is a domain extension rather
than a dependency of the core.

The core must let a host application:

- define a workflow as declared steps and protocols;
- discover agents by capability rather than concrete class;
- dispatch bounded task contracts with deadlines, budgets, permissions, and output schemas;
- maintain typed, versioned, scoped state with an auditable execution history;
- evaluate static, contextual, and adaptive policies without granting agents control;
- execute and recover deterministically under explicit failure containment;
- replay control decisions and reproduce experiments from recorded versions and inputs.

The framework is **not** a VR engine, LMS, model provider, database, vector store, or a
replacement for external agent frameworks. It owns the coordination/control semantics,
state ownership, policy enforcement, execution governance, and reproducible observability
at the boundaries of those systems.

### 1.1 Design principles

1. **Deterministic control, probabilistic intelligence.** Agents and models propose
   structured outputs; deterministic infrastructure authorizes, validates, and commits
   every control transition and state change.
2. **Explicit coordination.** Every agent interaction is a declared workflow step and a
   validated handoff contract, represented in events and traces.
3. **Context-aware adaptation.** Decisions use explicit, versioned context assembled from
   evolving environment/session/learner/group state rather than ad hoc message history.
4. **Evidence-grounded execution.** Decisions record the evidence, state revision,
   policy version, contract, and execution history that produced them.
5. **Domain-independent infrastructure.** Core contracts and runtime know no RAR,
   WebXR, or LMS types; domains extend the core through adapter packages.

### 1.2 Non-goals for P1–P3

- unrestricted agent-to-agent conversation, agent-created agents, or self-modifying
  permissions;
- recursive hierarchical coordination;
- a full event-sourced rewrite or distributed workflow engine;
- production multi-tenant hosting, VR rendering, model hosting, or LMS features;
- changing RAR v1/v2/v3 evaluation data, metrics, or historical records;
- requiring a model provider for deterministic core operation or tests.

---

## 2. Four-plane architecture

The planes are logical boundaries. P1/P2 may run entirely in one Python process.

```
Application / Environment Layer
  immersive learning, collaborative environments, simulations, other stateful apps
        |
Integration & Execution Plane
  environment adapters (WebXR, HTTP/CLI, event streams), action brokers,
  model/provider adapters, storage adapters, local execution backend, worker port
        |
Control Plane
  Orchestration Engine (workflow lifecycle), Coordination Manager (protocols,
  capability discovery, delegation, handoffs, conflicts), Policy Engine
  (static/contextual/adaptive), Execution Supervisor (validation, timeout,
  cancellation, recovery), State Manager (authoritative commits)
        |
Agent Intelligence Plane
  Agent Registry & Capability Discovery, agent runtime/invocation, capability
  contracts, model-provider binding, domain agents (extension packages)
        |
Context & Knowledge Plane
  typed/scoped state snapshots, context assembler/read models, evidence and
  knowledge services, provenance, journal/checkpoint storage
```

Cross-cutting capabilities apply to every plane: **governance, observability,
evaluation, security, audit, and reproducibility**.

### 2.1 Control Plane

| Component | Owns | Must not do |
|---|---|---|
| **Orchestration Engine** | Workflow definitions/versions, run creation, lifecycle state machine, scheduling order, final run outcome. | Invoke agents directly without the supervisor; let agents edit workflows. |
| **Coordination Manager** | Capability discovery/selection, protocol execution (sequential, parallel, review-verification, conditional escalation), task contract creation, dependency wiring, handoff validation, conflict resolution, single-level bounded delegation. | Own authoritative state; let agents talk outside declared handoffs; grant capabilities. |
| **Policy Engine** | Static/contextual policy evaluation, adaptive selection among permitted actions, constraint derivation, versioned explanations. | Invent new permissions/actions; write state; bypass control-plane enforcement. |
| **Execution Supervisor** | Bounded invocation, deadline/budget checks, output-schema validation, retry/repair/fallback decisions, cancellation, failure containment, state-proposal dispatch. | Mutate state directly; retry non-idempotent external actions without reconciliation. |
| **State Manager** | Sole commit authority for typed scoped state, revision checks, atomic journal append, read-model versioning, retention/erasure operations. | Let agents or arbitrary modules write snapshots directly. |

**Lifecycle ownership:** the Orchestration Engine owns run transitions; the State Manager
commits state changes; the Coordination Manager owns task/handoff semantics; the
Supervisor owns per-attempt execution and recovery. No other component performs these
responsibilities.

### 2.2 Agent Intelligence Plane

- **Agent Registry / capability discovery:** immutable registry of capability descriptors.
  Discovery matches requested capability, input/output contract versions, required
  permissions/scopes, and availability constraints. It never selects an agent outside the
  contract.
- **Agent contracts:** an agent is a leaf capability provider. It receives an immutable
  `TaskContract` and a scoped `ContextView`; it returns an `AgentResult` envelope with
  declared status/output/usage and optional state-change proposals. It does not receive a
  state store handle, event bus write access, other agents' addresses, or authority over
  workflow transitions.
- **Capability identity:** workflows request capability IDs (for example
  `misconception_analysis`), never concrete agent IDs or classes. An explicit agent
  binding may be supplied by host configuration, but is still validated against the
  capability/version contract.
- **Provider boundary:** model providers are adapters used by agents. Provider calls are
  treated as fallible external effects with timeouts, budgets, usage accounting, and
  recorded response references. Core orchestration never depends on a provider SDK.
- **Domain agents:** RAR agents and future domain intelligence live in extension packages
  and implement core contracts; the core imports no concrete domain agent.

### 2.3 Context & Knowledge Plane

- **State store:** typed, versioned snapshots for distinct scopes (section 4).
- **Context assembler:** builds immutable, redacted `ContextView`s from declared state
  scopes, evidence, workflow/task constraints, and history summaries. Each view records its
  input state revisions, included/excluded references, token/size budget, truncation and
  redaction reasons, and an assembly version/hash.
- **Knowledge services:** provider-neutral retrieval/evidence interfaces returning typed
  `EvidenceItem` records with source ID/type, version/hash, relevance, retrieval method,
  and timestamp. The core does not embed a vector database or retrieval algorithm.
- **Provenance:** state values and evidence carry observed/inferred/system provenance and
  confidence where applicable; inference records its method, inputs, and model/policy
  version when a model contributes.
- **Journal/checkpoints:** append-only ordered run/state history and resumable checkpoints
  (section 5). The journal is not an alternative write path for state.

### 2.4 Integration & Execution Plane

- **Environment adapters:** translate external events (WebXR join/chat/leave, HTTP/CLI,
  etc.) into typed framework inputs and translate approved outputs back to the host.
  Adapters do not decide policy or write state directly.
- **Execution backend port:** abstracts run scheduling, step dispatch, timers/deadlines,
  cancellation, and checkpoints. P1/P2 supply a local in-process async backend; a durable
  cross-process backend may implement the same port later.
- **Action broker:** agents cannot perform environment/tool side effects directly. A
  requested action must be declared in the task contract/capability, authorized by policy
  and scope, executed by a broker with an idempotency key, and recorded. Actions not on
  the allow-list fail closed.
- **Storage adapters:** implement state/checkpoint/journal/content-store ports.
  Default P1/P2 implementations are in-memory and/or local file-backed; durable
  production storage is supplied by the host.
- **Model/provider adapters:** isolated behind provider-neutral contracts; credentials are
  read at adapter initialization and never serialized, logged, or placed in traces.

### 2.5 Cross-cutting infrastructure

| Concern | Architectural requirement |
|---|---|
| **Governance** | Authentication, consent/scopes, retention, redaction, export/erasure integrate at boundaries and policy checks. Existing 2.0 governance contracts remain usable; v3 state/journal must honor erasure via content separation and tombstones. |
| **Observability** | Structured lifecycle events, handoff spans, policy decisions, contract validation results, state commits, and cost/latency metrics share correlation IDs (`run_id`, `task_id`, `attempt_id`, `trace_id`). |
| **Evaluation** | Deterministic scenarios, fault injection, ablations, and replay run against the runtime through public interfaces; evaluation code does not reach into private state. |
| **Security** | Capability/scope allow-listing, least-privilege context views, fail-closed authorization, secret-free logs, and content-minimized audit payloads. |
| **Audit** | Append-only journal with schema/policy/config versions and causal links; access to raw content is governed separately. |
| **Reproducibility** | Every run records framework/schema/policy/workflow/config hashes, seeds, deterministic clock, injected faults, and agent output references so control replay does not depend on live model calls. |

---

## 3. Core contracts

All cross-boundary models are immutable, extra-field-forbidding, explicitly versioned
when persisted or exchanged, and serializable to canonical JSON. Exact Python names will
be fixed in P1; the following fields are normative requirements, not final class names.

### 3.1 Capability descriptor

| Field | Purpose |
|---|---|
| `capability_id`, `capability_version` | Stable capability identity used by workflows. |
| `description` | Human-readable purpose, not used for authorization. |
| `input_contract`, `output_contract` | Schema IDs and versions the agent accepts/emits. |
| `required_permissions` / `required_scopes` | Maximum authority needed to execute a task. |
| `side_effect_class` | `none`, `read`, `state_proposal`, `external_idempotent`, `external_non_idempotent`. |
| `supports_parallel`, `deterministic` | Scheduling and replay hints; do not override validation. |
| `provider_requirements` | Optional model/tool requirements, never required by core scheduling. |
| `descriptor_version` | Version of the descriptor itself. |

Discovery resolves capability + compatible contract versions; ambiguity fails closed unless
the workflow explicitly names an agent binding that satisfies the descriptor.

### 3.2 Task contract

Every handoff uses a validated contract containing at least:

| Required element | Meaning |
|---|---|
| `task_id` | Unique task instance ID; idempotency basis together with `run_id`. |
| `workflow_run_id`, `step_id`, `parent_task_id` | Lifecycle/causal position, including single-level delegation. |
| `capability` + version | What the agent is authorized to do. |
| `structured_input` (or immutable artifact refs) | Schema-validated input; references are preferred for large/sensitive content. |
| `input_contract`, `output_contract` | Schema IDs/versions validated before dispatch and after return. |
| `deadline` / `budget` | Absolute or monotonic deadline plus token, cost, wall-time, and attempt limits. |
| `permitted_scope` | Allowed state read scopes/fields, tool/action IDs, data classes, and output delivery targets. |
| `status_result_contract` | Allowed statuses and required result/failure fields (`ok`, `failed`, `timeout`, `cancelled`, `rejected`, etc.). |
| `policy_decision_id` | Reference to the authorization that permitted this task. |
| `trace_id`, `causation_id`, `attempt` | Correlation and causal linkage. |

Validation occurs **before dispatch** (schema, capability match, scope subset of parent and
agent grant, budget non-negative within parent remaining budget, policy allow) and **after
return** (status/result consistency, output schema, permission/scope compliance, budget
accounting). A malformed or unauthorized handoff never becomes a workflow transition.

### 3.3 Agent result envelope

An agent returns a bounded envelope containing `task_id`, `attempt`, `status`, validated
`output` or typed `failure` (code, retryability, safe details), measured usage/latency,
optional `StateChangeProposal`s (never direct writes), and optional action requests.
Unknown fields, inconsistent status/output combinations, or scope violations fail
validation.

### 3.4 State-change proposal

Agents may only propose typed changes with target scope, expected revision, patch/value,
provenance (`observed`/`inferred`/`system`, source, evidence refs, method, confidence), and
the producing `task_id`. The State Manager accepts it only if the actor's task scope
permits the target, schema/version matches, revision precondition holds, and a policy
authorization is recorded. In P1/P2, the coordinator derives proposals from validated
results and is the only caller of the commit API.

---

## 4. State ownership and access scopes

### 4.1 Scopes

| Scope | Examples | Owner / writer | Typical readers |
|---|---|---|---|
| **Framework/run** | Run status, step states, budgets, checkpoints | Orchestration Engine / State Manager | Supervisor, observability, recovery |
| **Session** | Objective, activity, environment ID, participant IDs, public interaction turns | State Manager on validated transitions | Authorized workflow agents |
| **Environment** | Adapter-supplied observed facts (room state, tool status) | Integration adapter via validated events | Context assembler |
| **Learner** | Observed uncertainty/misconceptions, inferred understanding, assistance history, PII-governed metadata | State Manager via proposals | Least-privilege subsets only |
| **Group** | Participation distribution, unresolved disagreements, shared conclusions | State Manager via proposals | Equity/group agents with scoped view |
| **Task** | Task inputs, outputs, attempts, handoff records | Coordinator / Supervisor | Dependent steps via references |
| **Agent run** | Per-invocation diagnostics, provider usage, private scratch state | Assigned agent through bounded result envelope; runtime records lifecycle | Runtime/observability with redaction |
| **Knowledge** | Evidence items, source metadata, retrieval provenance | Knowledge services / State Manager | Agents through `ContextView` |
| **Policy/audit** | Policy versions, decisions, explanations, journal events | Policy Engine/State Manager; append-only | Authorized audit/evaluation only |

Scopes are **not** merged into a shared memory object. A `ContextView` composes only the
scopes/fields declared by a task contract, applies redaction and size limits, and records
the exact revisions and exclusion reasons.

### 4.2 Access rules

1. Agents hold no store/event-bus/journal write handle. The only channel is the returned
   result envelope and declared proposals/action requests.
2. Reads are explicit grants per capability/task: scope ID + fields + purpose + data class.
   A grant is narrowed by the parent task/workflow; delegation can never widen it.
3. Writes are commits by the State Manager only, with optimistic concurrency on
   `expected_revision`. A stale revision is rejected, not silently merged.
4. Every committed transition is appended to the journal with causal linkage to the task
   attempt and policy decision. State snapshot and journal append succeed or fail together.
5. Retention/erasure removes raw governed content and records a content-minimized tombstone;
   audit history remains structurally intact without retaining erased content.

### 4.3 Hybrid state semantics

- Authoritative snapshot per scope: immutable typed model, `schema_version`, `revision`,
  `updated_at`, `last_event_seq`, provenance-bearing fields.
- Journal: strictly ordered per run (and globally by storage-assigned sequence),
  idempotent by event ID, with hash chain/checkpoint support for integrity checks.
- Reconciliation: a snapshot can be rebuilt from a checkpoint plus journal events for
  consistency testing. Mismatch is a runtime failure, not silently repaired during a run.
- Deterministic replay uses the journal's recorded inputs/outputs/hashes rather than
  re-invoking models; rebuild is a verification capability, not the normal read path.

---

## 5. Lifecycle and workflow semantics

### 5.1 Run lifecycle

```
CREATED -> VALIDATING -> RUNNING -> (WAITING) -> COMPLETED
                                   |  |  \-> FAILED
                                   |  |  \-> HELD
                                   |  \----> CANCELLED
                                   \-------> PAUSED? (not in P1/P2)
```

- **CREATED:** workflow definition validated and run inputs recorded.
- **VALIDATING:** contracts, capabilities, permissions, scopes, budgets, and policy
  preconditions checked.
- **RUNNING:** coordinator advances ready steps; supervisor executes attempts.
- **WAITING:** bounded wait on an in-flight parallel branch or review/verification cycle;
  only when the workflow allows asynchronous completion. Not an unbounded human pause in
  P1/P2.
- **COMPLETED:** output contract satisfied and terminal transition committed.
- **HELD:** fail-closed stop requiring explicit policy/human resolution; no unauthorized
  action was executed.
- **FAILED:** unrecoverable error with recorded cause and containment result.
- **CANCELLED:** explicit cancellation; no further steps dispatched.

Every transition is an explicit event with `from`, `to`, `reason`, `actor`, triggering
event/task, policy version if relevant, and timestamp/sequence. Invalid transitions raise a
typed invariant error and do not alter state.

### 5.2 Task attempt lifecycle

```
PENDING -> READY -> DISPATCHED -> RUNNING -> SUBMITTED -> VALIDATING
                                              |             |-> SUCCEEDED
                                              |             |-> RETRY_READY (bounded)
                                              |             |-> REJECTED
                                              \-> FAILED / TIMED_OUT / CANCELLED
```

- A task may have bounded attempts; every attempt has its own ID, idempotency key, budget
  reservation, and trace record.
- `SUCCEEDED` requires validated output and accepted state proposal (if any).
- `REJECTED` means contract/validation failure; it never reaches downstream steps.
- `TIMED_OUT` and `CANCELLED` trigger supervisor recovery policy (retry/fallback/hold/fail)
  within the task and workflow budgets.

### 5.3 Coordination protocols

All protocols are declarations in a versioned `WorkflowDefinition` and are executed by the
Coordinator. Agents cannot add steps, choose peers, or spawn work.

1. **Sequential delegation:** ordered steps where step *n+1*'s input contract may reference
   step *n*'s validated output. Dependencies are explicit edges, not inferred from chat.
2. **Parallel execution:** independent ready branches run concurrently up to a declared
   fan-out limit; a deterministic aggregator step consumes a schema-validated set of branch
   results. Join semantics (all-required vs quorum) and partial-failure behavior are declared
   before execution.
3. **Review and verification:** `producer -> reviewer -> validator` as declared steps with
   bounded revise cycles. Reviewer verdicts are typed (`accept`, `revise`, `reject`);
   the coordinator, not the reviewer, decides whether another cycle is permitted. Cycle,
   time, and cost limits fail closed to `HELD`/`FAILED` according to policy.
4. **Conditional escalation:** a policy predicate over typed context/uncertainty selects a
   declared escalation path (specialist step, review step, hold, or host notification).
   The agent cannot escalate itself; only the coordinator evaluates the predicate and
   dispatches the declared target. Escalation cannot expand permissions.

**Conflict resolution:** incompatible results are resolved by declared workflow policy
(for example, policy-priority, quorum, or mandatory review). Unresolved conflict ends in
`HELD`, never in an ad hoc agent debate. Every conflict decision records inputs, rule
version, and outcome.

### 5.4 Bounded delegation

A delegated subworkflow:

- is referenced by a predeclared composite capability/workflow version;
- runs under one parent `workflow_run_id` and `parent_task_id`;
- inherits the parent's deadline and budget minus already-reserved amounts, and receives
  only a subset of parent permissions/scopes;
- has at most one delegation level in P1/P2 and cannot register agents or alter policy;
- records all internal handoffs under the same trace with causal parent links;
- returns one validated result envelope to the parent coordinator; failures propagate as
  typed failures and are bounded by the parent's recovery policy.

---

## 6. Policy subsystem and adaptive decisions

### 6.1 Three policy layers

| Layer | Role | Change process |
|---|---|---|
| **Static** | Non-negotiable invariants and prohibitions (e.g., no direct answer leakage in RAR, forbidden actions, permission ceilings). | Code/version-controlled rules; evaluated fail-closed; cannot be overridden by contextual/adaptive layers. |
| **Contextual** | Explicit conditions on typed state/context (e.g., escalation after repeated misconception, participation threshold). | Versioned rule definitions and tests; deterministic evaluation over recorded context revision. |
| **Adaptive** | Selects among **already-permitted** actions/thresholds based on recorded evidence and uncertainty (e.g., hint vs reflection vs tutor intervention). | Versioned policy artifact, offline/controlled evaluation, explicit promotion with recorded inputs and approval; no runtime self-modification. |

The adaptive layer may rank or choose among authorized actions. It cannot create an
action, widen a scope, bypass a static rule, or mutate itself/other policies during a run.
Policy evaluation is deterministic for a fixed `(policy_version, context_revision,
evidence, seed)`; any model-assisted recommendation is an input proposal validated and
recorded like any other agent output.

### 6.2 Decision record and explanation

Every policy decision that affects control records:

- `decision_id`, `run_id`, `task_id`, `policy_id` and `policy_version` (plus parent policy
  versions and config hashes);
- `input_context_ref` (state scope revisions, evidence IDs/hashes) and an input hash;
- per-rule outcomes with rule IDs/versions and reasons;
- considered allowed actions, selected action, rejected alternatives and why;
- uncertainty estimate and calibration source when applicable (otherwise explicitly
  `unknown`);
- explanation text derived deterministically from the recorded inputs/outcomes;
- whether the action was allowed/denied/held and the downstream transition it caused.

If required inputs, policy version, or uncertainty information are missing, evaluation
fails closed (`deny`/`hold`/escalate to a declared path) rather than guessing. An
explanation must be reproducible from the decision record alone; free-form LLM rationales
are supplemental evidence, never the authoritative explanation.

### 6.3 Adaptation process (separate from runtime autonomy)

1. Record outcomes and decision records in the journal.
2. Evaluate candidate threshold/weight changes offline or in a shadow run using versioned
   evidence.
3. Produce a candidate policy artifact + evaluation report + diff.
4. Approve/promote to a new immutable policy version through explicit configuration.
5. Runtime selects the active approved version; changes are visible in run manifests.

This separates adaptation (policy/state/threshold evolution) from autonomous control.
Rollback is selecting a prior approved version.

---

## 7. Execution, recovery, replay, and fault handling

### 7.1 Supervisor responsibilities

- Enforce per-attempt deadline and workflow/task budgets before and during invocation.
- Validate requests/results against contracts; validate proposals and actions against scopes.
- Apply bounded recovery: retry only retryable/transient failures; schema repair only where
  declared and bounded; policy-approved fallback only where declared; otherwise `HELD` or
  `FAILED`.
- Cancel in-flight work on run cancellation and ensure late results cannot commit state
  (attempt ID/state check rejects stale completions).
- Contain failures to the task/run boundary and record fault details without secrets or raw
  sensitive content.
- Record every dispatch, result, validation, recovery action, and state commit in the
  journal.

### 7.2 Idempotency and duplicate suppression

- `(run_id, task_id, attempt)` and an idempotency key identify each dispatch.
- Duplicate events/results are detected in the journal and do not cause duplicate state
  commits or actions.
- A restarted run reconciles in-flight tasks before dispatch: completed-and-recorded tasks
  are not re-run; interrupted tasks are retried only within budget and only if safe;
  `external_non_idempotent` actions with unknown outcome become `HELD`/reconciliation items.

### 7.3 Deterministic replay modes

1. **Control replay (required in P2):** given the recorded run manifest (code/package
   version, schema versions, workflow definition, policy versions, config hashes, seed,
   deterministic clock, injected-fault schedule, and recorded agent results/actions),
   re-execute orchestration/supervision/state transitions without calling live models.
   Result: identical lifecycle, handoffs, policy decisions, and state revisions.
2. **Consistency rebuild:** rebuild a snapshot from checkpoint + journal tail and compare
   revision/hashes.
3. **Stochastic re-execution (optional later):** re-invoke probabilistic agents under a
   recorded config/seed where supported; not expected to be bit-identical and not used as
   deterministic replay evidence.

### 7.4 Fault-injection hooks

Fault injection is a first-class test adapter behind internal ports, not scattered
`if test` branches. Supported deterministic injection points include agent dispatch,
before/after result commit, state commit, journal append, checkpoint write, deadline/clock,
cancellation, duplicate/out-of-order delivery, policy evaluation, provider response, and
event sink. The injector is configured by seed and event index and recorded in the run
manifest; production configuration disables it fail-closed.

---

## 8. Six non-negotiable invariants

| ID | Invariant | Enforcement mechanism | Required verification |
|---|---|---|---|
| **I1** | **No agent directly mutates framework execution state.** | Agents receive immutable contracts and `ContextView`; no store/event/journal handles; only typed proposals/action requests; State Manager is sole commit path. | Interface/type tests, attempted direct-write tests, scope/proposal tests, runtime trace check that all writes have a commit event. |
| **I2** | **No agent executes outside declared permissions/capabilities.** | Capability descriptors + task `permitted_scope`; discovery/validation reject unlisted capability; action broker allow-list; delegation narrows never widens. | Negative tests for undeclared capability, scope escalation, forbidden tool/action, delegated wildcard; fail-closed tests. |
| **I3** | **Every coordination handoff uses a validated contract** (`task_id`, capability, structured input, deadline/budget, output contract, permitted scope, status/result). | Single handoff validator used before dispatch and after return; missing/invalid fields reject with no transition; no agent-to-agent channel exists. | Contract schema tests, missing-field/malformed-output tests, budget/deadline tests, handoff trace completeness test. |
| **I4** | **Every workflow has a traceable lifecycle and execution history.** | Explicit lifecycle state machine; every transition/step/handoff/recovery/state commit journaled with causal IDs and versions; invalid transitions rejected. | State-machine property/invariant tests, crash/replay tests, trace completeness checks, invalid-transition tests. |
| **I5** | **Every adaptive policy decision is explainable via recorded inputs and policy versions.** | Versioned policy artifacts; decision record captures context revisions, evidence, outcomes, uncertainty, alternatives; deterministic explanation; fail-closed on missing inputs. | Decision-record schema tests, replay-from-record-only tests, missing-input/unknown-version tests, adaptation promotion/rollback tests. |
| **I6** | **Every new capability exposes an independent testable interface.** | Capability descriptor + versioned input/output contract + contract tests; no capability reachable only through private/domain-specific coupling; public interfaces testable with mock agents. | New-capability checklist, contract test suite per capability, registry/discovery test without importing domain package, example external capability test. |

Additional supporting invariants enforced by the same machinery:

- Single-writer state commits with optimistic revision checks; no lost updates.
- Every action/side effect is authorized, idempotency-keyed, and recorded.
- A failed/cancelled/timed-out attempt cannot later commit state or deliver output.
- Static policies cannot be overridden by contextual/adaptive layers.

Invariants are runtime-enforced and test-enforced. A passing finite test suite is evidence,
not proof of absolute safety; P5 also includes state-machine and property-based tests.

---

## 9. Package evolution (direction, not immediate creation)

New responsibilities go into new modules/subpackages without rewriting 2.0 modules in
place:

- `coordination/` — descriptors, discovery, task contracts, protocols, handoff validation,
  conflict rules, bounded delegation.
- `runtime/` — lifecycle, supervisor, local execution backend, checkpoints, journal/run
  store, replay, deterministic fault injection.
- `state/` — revisioned typed state manager, scoped views/projections, journal integration.
- `context/` — context assembler, provenance helpers, knowledge-service contracts.
- Extend `policies/` with versioned static/contextual/adaptive components; keep existing
  RAR `PolicyEngine` behavior intact.
- Extend `observability/` with v3 run/handoff event/trace records; keep existing
  `DecisionTrace` schema/readers working.
- Domain packages/adapters integrate via contracts (RAR, knowledge, WebXR, second
  non-WebXR adapter); core imports no domain agents.

Existing `AMXFL()` and `AMXFLSession.process(...)` remain unchanged as the deterministic
2.0-compatible facade. The v3 runtime is a separate facade/composition over the same
shared primitives where safe; migration is incremental and covered by regression tests.

---

## 10. Compatibility and open decisions for sign-off

**Compatible by construction:**

- Frozen `benchmarks/v1`, v2/v3 evaluation evidence, and `legacy/` remain untouched with
  verified manifests.
- Existing 133 tests remain regression tests and must keep passing.
- Default `AMXFL()` remains provider-free and deterministic.
- Storage and messaging remain interface-based; P1/P2 default to in-process/local adapters.

**Decisions requiring P0 approval:**

1. Approve the bake-off choices (centralized coordinator + single-level bounded
   delegation; hybrid typed/scoped state + journal; in-process async with durable-ready
   checkpoint port).
2. Confirm the P1/P2 scope excludes a cross-process backend and recursive delegation.
3. Confirm whether a git baseline is initialized before P1 or archive+manifest snapshots
   remain the baseline mechanism.
4. Confirm that policy explanation authority is the deterministic decision record, with
   model-generated rationale treated only as supplemental metadata.
