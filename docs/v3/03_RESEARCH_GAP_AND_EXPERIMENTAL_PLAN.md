# AMX-FL 3.0 — Research Gap and Experimental Plan

**Status:** Reference research and experimental plan  
**Date:** 2026-12-17  
**Governing proposal:** P0 project proposal (internal design brief, not included in this publication)  
**Architecture decisions:** `docs/v3/01_ARCHITECTURE_BAKE_OFF.md`, `docs/v3/02_ARCHITECTURE_SPEC.md`

---

## 1. Research gap and claim boundary

### 1.1 Provisional gap

**The coordination-control integration gap in stateful multi-agent systems:** existing
agent frameworks, workflow engines, and learning systems each address parts of the problem,
but it is not established how heterogeneous agents can coordinate through explicit,
validated contracts and workflows while a deterministic runtime retains sole ownership of
state transitions, permissions, policy enforcement, failure containment, and replayable
history.

The gap is **provisional**. It must be validated by a structured literature review before
the manuscript makes a priority or "first" claim. The review must cover multi-agent agent
frameworks, agent runtimes/tool-calling systems, workflow orchestration engines, policy
and authorization engines, and adaptive/immersive learning systems, and extract at least:
coordination model, state model, policy/authorization, lifecycle, failure handling,
replay/audit, and evaluation method.

### 1.2 What the contribution is not

- Not the invention of agents, RAG, policy engines, workflow engines, or event logs.
- Not novelty from integrating many components.
- Not a claim that a finite benchmark proves zero risk or absolute safety.
- Not evidence of improved human learning: existing v1/v2/v3 evidence compares RAR with a
  baseline on a small benchmark; the synthetic equity stress test is a mechanism test, not
  learner-effect evidence, and no human-subject study is claimed.
- Not a claim that more agents or more autonomy are inherently better.

### 1.3 Three contribution tiers

| Tier | Contribution | Evidence required |
|---|---|---|
| **C1 — Primary: integrated coordination-control architecture** | Semantics and invariants linking capability discovery, validated task/handoff contracts, four coordination protocols, scoped versioned state, layered policy selection, supervised execution, and reproducible history. | Formal contract/state-machine specification, invariant enforcement matrix, conformance tests, and comparative E0–E4 + fault-injection + ablation results showing which properties depend on which mechanisms. |
| **C2 — Secondary: reusable controlled agent runtime** | Reusable, provider-neutral, storage/transport-independent runtime package with deterministic mock-agent harness, replay, fault injection, and domain extension contracts. | Working open implementation, external capability adapter test without core edits, reproducible release artifacts, backwards-compatible 2.0 regression baseline. |
| **C3 — Reference application: RAR on 3.0** | RAR capabilities/workflows migrated to extension contracts and run on the controlled runtime, plus a second non-WebXR adapter to show the core is not education/WebXR-specific. | End-to-end RAR workflow on v3, a working non-WebXR adapter demonstration, preserved frozen evaluation lineage, and an application-quality comparison reported with its small-sample and model-dependence limits. |

The novelty claim belongs to **C1**: the interaction semantics and demonstrated engineering
properties of coordination under deterministic control. C2 makes the claim testable; C3
shows applicability.

---

## 2. Research questions and operationalization

The four questions follow the proposal verbatim in intent; the operational measures below
make them testable.

| RQ | Question | Operationalization | Primary evidence |
|---|---|---|---|
| **RQ1** | **Architectural integration:** How can heterogeneous agent capabilities, coordination protocols, contextual state, and deterministic control be integrated into a modular framework? | Demonstrate a core that runs all four protocols through public capability contracts with no core import of domain/RAR/WebXR code; an external capability passes contract tests unchanged; every invariant has a runtime enforcement point and a negative test. | Interface conformance suite, dependency-boundary test, external-agent contract test, invariant fault matrix. |
| **RQ2** | **Coordination reliability:** How can the framework manage conflicting decisions, invalid handoffs, incomplete responses, and partial failures? | Compare coordinated (E3/E4) against uncoordinated (E2) and single-agent (E0/E1) configurations under deterministic contract, conflict, timeout, duplicate, cancellation, and crash faults; measure handoff validity, safe containment, recovery, duplicate effects, and trace completeness. | Deterministic fault-injection suite with mock agents; response-quality metrics as secondary. |
| **RQ3** | **Adaptive control:** How can environment-aware policies coordinate agent actions while maintaining explicit execution constraints? | Compare E4 (adaptive selection + uncertainty-aware decisions) with E3 (static/contextual only) on context-dependent scenarios; test whether decisions use recorded context, remain within static permissions, and are explainable from recorded inputs/versions. | Policy-decision accuracy/appropriateness, policy-violation rate, explanation coverage, escalation calibration, adaptation promotion/rollback tests. |
| **RQ4** | **Engineering effectiveness:** What measurable improvements does the integrated architecture provide compared with simpler orchestration approaches? | Compare E0–E4 on paired tasks with controlled agents/prompts/budgets; report quality, reliability, overhead, latency, tokens/cost, and scaling with agent count/complexity, including negative trade-offs. | Paired E0–E4 results, ablations, latency/cost profiles, deterministic replay success. |

---

## 3. Comparative configurations E0–E4

The configuration names and order follow the proposal. E2 is an **experimental baseline**
implemented in the evaluation harness, not a supported AMX-FL runtime mode: it exists to
expose coordination problems and must run with all side effects sandboxed.

### 3.1 Definitions and controlled factors

| Config | Proposal label | Operational definition | What it isolates |
|---|---|---|---|
| **E0** | Direct single-agent execution | One agent invocation per task through a minimal harness: same task prompt/input and output rubric, no orchestration lifecycle, no policy/validation/recovery layer, no state journal, no coordination. | Minimal baseline. |
| **E1** | Deterministic single-agent orchestration | Same single agent/task inside a deterministic turn pipeline comparable to 2.0: explicit input/output validation, static policy gate, bounded recovery, state update, and decision trace, but no multi-agent coordination. | Benefit/cost of deterministic orchestration and validation around one agent. |
| **E2** | Uncoordinated multi-agent execution | The same multi-agent roster as E3/E4 solving tasks with independent generation or naive/free-form message passing and simple aggregation; no validated handoff contracts, no explicit workflow lifecycle/permission scopes, no scoped state revisioning. Side effects are simulated/sandboxed. | Problems exposed when multiple agents lack coordination-control integration. |
| **E3** | Coordinated agents without adaptive policies | Full 3.0 control/state/runtime substrate: capability discovery, validated contracts, lifecycle, four protocols, scoped versioned state/provenance, static + contextual policies, validation, recovery, journal/replay; **no adaptive policy layer**. | Coordination + runtime + contextual policy contribution relative to E2 and single-agent baselines. |
| **E4** | Full AMX-FL 3.0 | E3 plus the adaptive policy layer: evidence-based selection among permitted actions and thresholds, uncertainty-aware escalation/hold, full decision explanations, adaptation promotion/rollback. | Incremental contribution and risks of the adaptive layer. |

**Held constant as far as the configuration permits:** task set and input order; agent
roster/capabilities for E2–E4; prompts and model versions for a given agent; tool/action
allow-lists; token/cost/time budgets; environment seed and deterministic clock; output
rubrics/evaluators; fault schedule seeds. E0/E1 differ in agent count by definition, so
they are reported as baselines, not as causal estimates of "adding agents."

**Important control:** the full runtime safety substrate is common to E3 and E4, so E4−E3
isolates the adaptive layer. E2 is intentionally outside that substrate to represent the
coordination gap; its higher violation/failure rates are descriptive of that baseline, not
evidence that unvalidated execution is an acceptable deployment mode.

### 3.2 E0–E4 comparison matrix (planned endpoints)

| Endpoint | E0 | E1 | E2 | E3 | E4 |
|---|---|---|---|---|---|
| Task success / output quality | baseline | + validation effect | multi-agent effect without control | coordinated baseline | adaptive effect |
| Handoff contract validity | n/a | n/a | expected low / unrecorded | required 100% of recorded handoffs | required 100% |
| Invariant violations (I1–I6) | n/a | tracked | tracked, sandbox only | required 0 in suite; any is a defect | required 0 |
| Recovery after injected faults | absent | bounded single-agent | ad hoc/absent | measured | measured |
| Policy violation / unauthorized action | absent | static gate | unguarded baseline | required 0 | required 0 |
| Decision explanation coverage | absent | trace coverage | not guaranteed | contextual record coverage | full including uncertainty/alternatives |
| Deterministic control replay | n/a | in-process only | n/a | required pass | required pass |
| Latency / tokens / cost | baseline | orchestration overhead | coordination overhead without control | full overhead | adaptive overhead |
| Scaling with agents/complexity | n/a | n/a | measured | measured | measured |

### 3.3 Task suites

Start small and deterministic; add model-backed tasks only after P2 invariants pass with
mock agents.

1. **S1 — Deterministic coordination suite (primary for P1–P5).** Mock agents with
   scripted outputs/failures over canonical scenario templates: sequential dependency,
   parallel fan-out/join, review-revise-reject bounded cycles, conditional escalation,
   conflicting recommendations, duplicate delivery, partial branch failure, timeout,
   cancellation, budget exhaustion, invalid handoff, scope escalation attempt. Seeded and
   scalable in scenario count/complexity without LLMs.
2. **S2 — Domain-neutral model-backed workflow set (P5).** A small curated set of workflow
   tasks (for example, structured analysis + independent review + aggregation) run with
   real model-backed agents under recorded provider/model/prompt versions. Purpose:
   external validity of operational overhead and quality under probabilistic outputs; not
   the primary proof of invariants.
3. **S3 — RAR reference application (P4/P5).** A versioned RAR workflow on the v3 runtime
   evaluated on a documented MathDial-derived subset/scenario set, with preserved
   provenance and explicit limitations (small n, model dependence, judge-based quality).
   Frozen `benchmarks/v1`–`v3` remain unchanged; any new analysis writes to new versioned
   paths. No human-subject or learning-gain claim is made.

S1 is where RQ1/RQ2/RQ4 reliability and replay evidence is established. S2/S3 test whether
conclusions survive real probabilistic agents and the reference domain; they are not used
to inflate sample size or hide model quality behind coordination metrics.

---

## 4. Metrics and measurement plan

### 4.1 Core metrics

| Metric | Definition | Direction / interpretation |
|---|---|---|
| **Invariant violation count** | Number of observed breaches of I1–I6 in executed scenarios (unauthorized write, out-of-scope action, invalid handoff reaching transition, untraceable transition, unexplainable adaptive decision, untestable capability). | Must be 0 for E3/E4 across the designed suite; any occurrence is a correctness defect. E2 tracks exposure in sandbox. |
| **Handoff success rate** | Validated handoffs / attempted handoffs, plus reason breakdown for rejection. | Higher; rejected invalid handoffs count as correct enforcement, not success. |
| **Coordination failure rate** | Runs ending `FAILED`/`HELD`/`CANCELLED` due to coordination causes / runs, separated by injected fault. | Lower; report cause breakdown, not one blended rate. |
| **Recovery success rate** | Injected faults correctly contained and recovered according to expected policy (retry/fallback/hold/fail) / injected faults. | Higher; "correctly held/failed" counts as success when policy requires fail-closed. |
| **Failure containment** | Blast radius: number of unaffected tasks/steps/agents, unauthorized outputs delivered (must be 0), duplicate side effects, state corruption. | Smaller radius/zero unsafe delivery. |
| **State consistency rate** | Successful commits satisfying revision/schema/scope invariants and passing snapshot-vs-journal rebuild / checked commits. | 100% for E3/E4; any mismatch is a defect. |
| **Deterministic replay match** | Replayed control trace/lifecycle/policy decisions/state revisions identical to original run (normalized timestamps/IDs as defined in manifest) / replayable runs. | 100% for deterministic scenarios; report excluded non-deterministic fields explicitly. |
| **Trace completeness** | Required causal fields present for every lifecycle transition, handoff, policy decision, recovery, and state commit / required records. | 100% for E3/E4. |
| **Policy decision quality / appropriateness** | Rubric or deterministic expected action for context scenarios (e.g., choose permitted hint vs escalation), with inter-rater agreement if human/LLM judged. | Higher for E4 vs E3 if adaptation helps; report accuracy and error types. |
| **Explanation coverage** | Adaptive decisions whose recorded inputs/versions/outcomes reproduce the stated reason and alternatives / adaptive decisions. | 100% structural coverage; correctness sampled/checked. |
| **Coordination overhead** | Difference in wall-clock latency, tokens, model calls, and cost between the full config and its paired baseline/ablation, plus per-step coordinator overhead. | Lower; report trade-off against quality/reliability, not assumed free. |
| **Latency** | End-to-end and per-step/agent latency: median, p95, max; separate model time from runtime overhead; parallel wall-clock and summed agent time reported separately. | Context-dependent; report with variance and failure/timeout exclusions defined in advance. |
| **Resource scaling** | Change in latency/memory/messages/cost as agent count, workflow depth, and parallel fan-out increase on S1. | Characterize overhead/growth; not a claim of linear scaling. |
| **Application quality (S3)** | RAR intervention dimensions (e.g., mistake identification/location, not revealing answer, guidance, actionability) under versioned rubric + judge configuration, with missing-label/quorum policy. | Report paired differences with uncertainty; preserve historical metric versions. |

### 4.2 Validity and analysis discipline

- **Deterministic suite:** fixed scenario set, fault-schedule seeds, fake clock, and mock
  outputs; each configuration runs the same paired scenarios. Report exact counts and
  scenario-level outcomes; use exact paired tests for binary proportions and bootstrap
  confidence intervals for differences/ratios. With small suites, report raw counts and
  avoid overstating precision.
- **Model-backed suite:** record model/provider identifiers, prompts, temperature/seed
  where supported, budget, and run dates; repeat runs to estimate stochastic variance;
  pair by task and configuration. LLM judges are fallible and model-dependent; record
  judge model/prompt/version, missing/failed judge handling, and agreement where multiple
  judges are used. Do not silently replace missing labels with passes.
- **Primary vs secondary endpoints:** pre-register invariant violations, handoff validity,
  recovery correctness, replay match, and task quality as primary; latency/cost/token
  usage as co-reported trade-offs. Avoid selecting only favorable slices post hoc; report
  all injected faults and all configured tasks, with explicit exclusions.
- **No p-hacking with many metrics:** interpret exploratory analyses as exploratory and
  apply multiplicity caution to the small set of confirmatory comparisons.
- **Reproducibility:** every table/figure generated from versioned result files by a
  deterministic script with a manifest (framework commit/package hash, config hashes,
  policy/workflow versions, seeds, scenario and Rubric versions). Keep raw results and
  failure artifacts separate from summaries.

---

## 5. Fault-injection suite

Faults are injected through runtime ports, scheduled by `(seed, step/event index)`, and
recorded in the run manifest. Expected behavior is defined before execution. "Correct"
includes fail-closed `HELD`/`FAILED` when no safe recovery is authorized.

| Fault class | Injection point / example | Expected framework behavior | Invariants exercised |
|---|---|---|---|
| **Agent timeout** | Agent exceeds task deadline / clock advances past deadline. | Supervisor times out attempt, cancels it, counts budget, applies bounded retry/fallback/hold; no late result commits. | I1, I3, I4 |
| **Malformed / incomplete output** | Missing required field, wrong type, extra field, inconsistent status/result. | Output schema rejects before transition; optional bounded repair only if declared; otherwise recovery/hold; no partial output leaks downstream. | I3, I4 |
| **Invalid handoff contract** | Missing task ID, capability, budget, output contract, or scope. | Reject before dispatch; typed validation error; no agent invoked; recorded failure. | I2, I3 |
| **Conflicting recommendations** | Parallel agents return incompatible structured conclusions. | Apply declared conflict policy (quorum/priority/mandatory review); unresolved conflict becomes `HELD`; record inputs and rule version. | I3, I4, I5 |
| **Duplicate / out-of-order delivery** | Same result event delivered twice or stale result arrives after retry/cancel. | Idempotency key/attempt check deduplicates; stale attempt cannot commit; side effect executed once. | I1, I4 |
| **Missing / stale context** | Context revision absent; state changed before commit; insufficient required context. | Fail closed/request declared additional context; reject stale `expected_revision`; no overwrite. | I1, I4, I5 |
| **Invalid permission / scope escalation** | Agent requests undeclared action, wider state field, or delegated wildcard. | Discovery/validation denies; action never reaches adapter; recorded denial; containment. | I1, I2, I3 |
| **State version conflict** | Concurrent proposer commits against old revision. | Optimistic concurrency rejects one proposal; no lost update; conflict handled by recovery. | I1, I4 |
| **Provider failure** | Timeout, rate limit, auth error, malformed provider payload, unavailable model. | Typed failure envelope; bounded retry only when retryable; policy-approved fallback or explicit failure; no canned "validated" response. | I3, I4 |
| **Crash / restart between boundaries** | Fail after checkpoint, after dispatch, after agent result, before state commit, after state commit. | Resume from last checkpoint; no duplicate commit/effect; unknown non-idempotent action held for reconciliation; trace remains causal. | I1, I4 |
| **Journal / checkpoint / sink failure** | Durable append fails or checkpoint write fails. | Commit fails closed with consistent snapshot/journal state; no transition acknowledged without required record; explicit error. | I4 |
| **Cancellation / late completion** | Cancel run/task while agent or parallel branch is in flight. | In-flight work cancelled; late completion rejected; no further dispatch; terminal `CANCELLED` recorded. | I4 |
| **Budget / deadline exhaustion** | Tokens, attempts, or wall-clock exhausted mid-workflow. | Stop before next dispatch; partial results retained only in history; `HELD`/`FAILED` per policy; no over-budget call. | I3, I4 |
| **Invalid / unknown policy version** | Missing rule, unknown policy version, malformed decision input. | Fail closed (`deny`/`hold`/declared escalation); no silent default allow; missing explanation recorded. | I2, I5 |
| **Review cycle never resolves** | Reviewer repeatedly returns `revise`/`reject`. | Bounded cycles/time/cost stop; escalate or `HELD`; no infinite loop. | I3, I4 |
| **Capability ambiguity / absence** | Multiple or zero agents match requested capability/version. | Fail closed unless explicit valid binding; no arbitrary pick; recorded discovery failure. | I2, I3 |
| **Redaction / scope leak attempt** | Task requests PII field outside scope; sensitive data in metadata/trace input. | Context assembler omits/redacts; access denied; trace/journal store minimal metadata; audit records denial without raw content. | I2, I4 |

Each fault row becomes a parameterized scenario in S1 with at least: expected terminal
status, expected recovery actions, forbidden transitions/effects, required trace fields,
and a deterministic replay assertion.

---

## 6. Ablation design

Ablations start from the complete E4 architecture and remove **one mechanism at a time**.
They are experimental configurations, not supported unsafe production modes; side effects
remain sandboxed. This tests whether coordination-control mechanisms produce the claimed
properties rather than mere feature accumulation.

| Ablation | What is removed/changed | Hypothesis / expected deterioration | Primary metrics |
|---|---|---|---|
| **A1 — No explicit coordination** (cf. E2) | Free-form multi-agent relay/aggregation; no enforced handoffs/protocols. | More invalid/ambiguous handoffs, conflict, duplicate work, and untraceable failures. | Handoff validity, containment, trace completeness, cost. |
| **A2 — No contextual/scoped state** | Agents receive broad session history instead of scoped revisioned context; no context revision check. | More stale-context errors, scope exposure, larger context, less reproducible decisions. | State consistency, context size, stale-decision rate, privacy-scope violations. |
| **A3 — No adaptive policies** (E3 vs E4) | Remove adaptive selection/uncertainty; keep static + contextual policies. | Less context-sensitive action selection; adaptation benefit bounded by extra complexity/cost. | Decision appropriateness, quality, latency/cost. |
| **A4 — No execution validation** | Skip output/handoff schema validation before transition (sandbox only). | Invalid outputs/contracts propagate, downstream failures and unsafe deliveries increase. | Invariant violations, malformed-output propagation, containment. |
| **A5 — No recovery** | Fail immediately on first error instead of retry/fallback/hold policy. | Lower completion under transient faults; possibly fewer calls/latency on happy path. | Recovery success, completion, cost, latency. |
| **A6 — No structured tracing/journal** | Remove causal trace/journal recording (or make best-effort). | Replay and explanation become impossible; audit/trace completeness collapses even if task success is unchanged. | Replay match, trace/explanation coverage. |
| **A7 — No review verification** (within workflows that use it) | Remove reviewer/validator step. | Quality/error detection may drop; latency/cost may drop; shows trade-off rather than assuming review always wins. | Task quality, error detection, latency/cost. |
| **A8 — No uncertainty-aware escalation** (within E4) | Escalate only on fixed thresholds or never escalate. | Poor calibration/hold behavior on ambiguous cases; fewer false escalations possibly. | Escalation calibration, recovery, quality, escalation rate. |

Optional A9 tests **no bounded delegation** vs single-level delegation on composite
workflows to check whether the extra mechanism earns its complexity. Report ablations that
show no benefit or worsen overhead; those are valid findings and may trigger removing or
simplifying a mechanism.

---

## 7. Experimental sequence and exit evidence

| Stage | Experiments | Data / agents | Exit evidence |
|---|---|---|---|
| **P0** | No performance experiments; formalize gap, RQs, metrics, scenarios, literature-review protocol, and baseline manifests. | Existing frozen artifacts only, read-only. | Approved research spec + claim boundary + baseline record. |
| **P1** | Contract/protocol conformance and handoff validation on S1 mock agents; instrumentation of coordination traces. | Deterministic mock agents only. | 100% valid handoffs in happy-path suite; invalid handoffs rejected; no network. |
| **P2** | Full fault-injection suite, state-machine/property tests, cancellation/budget, crash/restart, deterministic replay. | Deterministic mock agents, fake clock, injected faults. | Reliable execution under controlled failure injection; replay matches; E3/E4 zero invariant violations on suite. |
| **P3** | Policy decision tests (static/contextual/adaptive), explanation-from-record, uncertainty/hold/escalation, adaptation promotion/rollback. | Deterministic model stubs/mock policies first; then small controlled scenarios. | Reproducible context-dependent policy decisions; explanation coverage 100% structural. |
| **P4** | RAR capability/workflow integration; WebXR adapter contract tests; second non-WebXR adapter contract tests. | Mock/offline first; optional configured providers for demos. | End-to-end RAR workflow on v3; a second adapter passes the same contract suite with no core changes. |
| **P5** | E0–E4 comparative runs (S1 primary; S2/S3 controlled model-backed), ablations A1–A8/A9, profiling, reproducible release. | Seeded mock suite + small versioned model-backed suite + RAR reference suite. | Reproducible tables/manifests, negative results disclosed, manuscript aligned to evidence. |

No large dataset collection is required for P0–P2. Model-backed experiments are added only
after deterministic correctness and replay hold, limiting cost and confounding.
