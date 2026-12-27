# P4 Implementation Status — RAR Domain Package, Knowledge Service, and Environment Adapters

**Status:** Implemented for review  
**Date:** 2026-12-24  
**Scope:** Approved P4 slice only. Deterministic offline inputs, mock/local providers, and
in-memory adapters only; no real model/provider wiring, no network calls, no P5
experiments/ablations/manuscript, and no top-level package or release changes.

Existing 2.0 WebXR gateway (`src/amxfl/integration/webxr.py`), RAR agents, knowledge
retrieval library, policy engine, `AMXFL()`/`AMXFLSession` facade, frozen benchmark trees,
and legacy trees remain unchanged. P4 is additive: a domain extension package under
`src/amxfl/domains/rar/`, a domain-neutral knowledge-service wrapper under
`src/amxfl/context/`, and generic v3 environment-adapter modules under
`src/amxfl/integration/`.

## Implemented modules

| Path | Contents |
|---|---|
| `src/amxfl/context/knowledge.py` | Domain-neutral v3 `KnowledgeService` wrapping the retained 2.0 `amxfl.knowledge` retriever. Adds versioned `KnowledgeRetrieval`, typed `KnowledgeEvidence` with explicit provenance and content hashes, `KnowledgeVersionManifest` (service/retriever/strategy versions and source identities), deterministic `retrieval_hash`, and `to_evidence_items()` compatibility for validation/policy bridges. Accepts typed or mapping queries; accepts sources or an explicit retriever; fails closed on empty/invalid configuration. |
| `src/amxfl/context/__init__.py` | Additive exports of the v3 context/knowledge service APIs (top-level `amxfl` exports unchanged). |
| `src/amxfl/domains/rar/contracts.py` | Versioned RAR capability IDs and `v1` input/output contracts for all eight RAR capabilities, `RAR_CAPABILITIES` mapping, `RAR_CONTRACTS` model registry, and strict validation constraints (mastery uncertainty validator, scope/budget-relevant minimal inputs). |
| `src/amxfl/domains/rar/policy.py` | Deterministic, immutable P3 `LayeredPolicy` fixture for RAR pedagogy: static action ceiling/forbidden actions/scopes, required `session.learning_objective`, payload evidence requirement, answer-leakage guard, contextual repeated-misconception escalation, and adaptive candidate ranking with uncertainty threshold. |
| `src/amxfl/domains/rar/agents.py` | Eight deterministic offline `CapabilityAgent` implementations on the v3 `TaskContract`/`ScopedContext` boundary: knowledge retrieval, moderator assessment, policy gate (evaluates and journals a verified P3 decision through `PolicyDecisionService`), tutor draft, response validation (reuses the 2.0 composite validator), pedagogical evaluation, participation equity, and outcome recorder. Outcome recorder only returns a `StateChangeProposal`; no agent writes state directly. |
| `src/amxfl/domains/rar/workflow.py` | `register_rar_contracts`/`rar_contract_catalog`, `RarWorkflowInput`, `build_rar_agents`/`register_rar_capabilities`, and `build_rar_workflow` — an eight-step sequential `WorkflowSpec` (`knowledge → moderator → policy_gate → tutor → validation → evaluation → equity → outcome`) with `StepOutputRef` bindings, `session` state-scope declaration, `state_scope_ids`, and strict recovery (no retries). |
| `src/amxfl/domains/rar/__init__.py` | Additive RAR package exports of contracts, policy, agents, and workflow helpers. |
| `src/amxfl/integration/environment.py` | Generic v3 adapter port/contracts: `EnvironmentEvent`, `EnvironmentOutbound`, `EnvironmentError`, `EnvironmentSession`, `EnvironmentSessionDirectory`, `InMemoryEnvironmentSessionDirectory`, `EnvironmentTurnResult`, `EnvironmentTurnProcessor`, `EnvironmentAdapter`. Includes `StructuredEventAdapter`, the second non-WebXR adapter for JSON/HTTP/CLI-style events, delegating chat to an injected turn processor and enforcing governance auth/consent/audit at the boundary. |
| `src/amxfl/integration/webxr_v3.py` | `WebXRV3Adapter` wrapping the unchanged 2.0 `WebXRGateway`: maps generic `EnvironmentEvent` to `WebXRMessage`, delegates transport semantics to the gateway, and maps `WebXROutbound` to the common `EnvironmentOutbound` contract. |
| `tests/v3/support/adapter_contract.py` | Shared environment-adapter contract suite executed by both the WebXR and non-WebXR adapters. |
| `tests/v3/support/rar.py` | Deterministic RAR test fixtures, supervisor composition helper, and a v3 RAR workflow-backed turn processor used to exercise the non-WebXR adapter end to end. |
| `tests/v3/test_knowledge_service_p4.py` | P4 knowledge-service tests (version manifest, provenance/hashes, filtering/thresholds, explicit retriever/config errors, mapping query input, policy evidence-bridge hash alignment). |
| `tests/v3/test_rar_workflow_p4.py` | P4 RAR contract, agent, layered policy-gate, state-proposal, replay, and fail-closed tests. |
| `tests/v3/test_environment_adapters_p4.py` | P4 shared adapter contract suite for WebXR and non-WebXR adapters, RAR-backed end-to-end adapter test, fail-closed exception handling, dependency-boundary checks, and legacy export checks. |

## RAR capability contracts and workflow

| Capability | Input → Output contract | Deterministic behavior |
|---|---|---|
| `rar.knowledge_retrieval` | `rar.knowledge.in.v1` → `rar.knowledge.out.v1` | Calls domain-neutral `KnowledgeService`; returns versioned/provenanced retrieval. |
| `rar.moderator_assessment` | `rar.assessment.in.v1` → `rar.assessment.out.v1` | Deterministic situation assessment and action request from learner message/objective/catalog. |
| `rar.policy_gate` | `rar.policy.in.v1` → `rar.policy.out.v1` | Builds a P3 `PolicyEvaluationInput` from `ScopedContext` + evidence, evaluates layered policy, verifies and journals the decision through `PolicyDecisionService`, rejects non-allow or missing-action outcomes. |
| `rar.tutor_draft` | `rar.tutor.in.v1` → `rar.tutor.out.v1` | Requires an allowed selected action; drafts intervention-aligned text citing retrieval evidence. |
| `rar.response_validation` | `rar.validation.in.v1` → `rar.validation.out.v1` | Runs the unchanged 2.0 `CompositeResponseValidator` over the contract-supplied intervention/report. |
| `rar.pedagogical_evaluation` | `rar.evaluation.in.v1` → `rar.evaluation.out.v1` | Produces advisory evaluation from validation report and evidence presence. |
| `rar.equity_monitoring` | `rar.equity.in.v1` → `rar.equity.out.v1` | Computes participation equity report over declared turns/participants. |
| `rar.record_outcome` | `rar.outcome.in.v1` → `rar.outcome.out.v1` | Rejects invalid validation/non-compliant evaluation; returns a `StateChangeProposal` for the session scope only. |

The workflow declares `state_scope_ids={"session": session_id}` and requests only the
`session` scope. Every step's input and output contract is registered in the shared
`ContractCatalog` and validated pre-dispatch and post-return by the P2 supervisor. The
policy gate reads `session.learning_objective` from the immutable `ScopedContext` and
receives retrieval evidence through `StepOutputRef`; missing context/evidence, forbidden
or unlisted actions, unknown uncertainty, contextual escalation, and answer leakage all
fail closed before any tutor/validation/outcome step. The outcome step commits only
through the `StateManager` optimistic revision path; a failed or denied workflow leaves
the session snapshot unchanged. Replay uses the recorded task results and verifies
contract/handoff/journal chains without re-executing agents.

## Knowledge and provenance integration

- `KnowledgeService` wraps 2.0 retrieval without importing RAR/domain/agent/adapter code.
- Results are schema/service-versioned, carry source/strategy versions and typed
  provenance, and expose content hashes computed over the same canonical fields as the
  P3 policy evidence bridge (`context.knowledge.compute_evidence_hash` /
  `policies.bridge.evidence_content_hash`).
- `to_evidence_items()` preserves the 2.0 `EvidenceItem` contract so 2.0 validation and
  P3 policy context bridges receive the same evidence IDs and hashes.
- Raw evidence/query content is never copied into policy audit journal events; only
  hashes, IDs, versions, and decision metadata are journaled.

## Environment adapters and shared contract suite

- Adapters translate external host events (`join`/`chat`/`leave`/`ping`) into typed
  framework inputs and translate approved outbound results back to hosts. They do not
  choose policies or write framework state; chat turns are delegated behind the injected
  `EnvironmentTurnProcessor` port.
- `LearnerDataGovernor` performs authentication, consent, access authorization, and
  content-minimized audit recording at the adapter boundary.
- `StructuredEventAdapter` is a second non-WebXR adapter with no dependency on WebXR,
  domain packages, or core state internals.
- `WebXRV3Adapter` wraps the unchanged 2.0 `WebXRGateway` and maps both directions to the
  common port contract.
- Both adapters pass the same `run_environment_adapter_contract` suite, covering invalid
  schema, bad credentials/tokens, missing consent, missing learning objective, chat
  before join, identity/session mismatch, reconnect/leave/ping lifecycle, approved
  response translation, and absence of tokens/secrets/raw learner content in outbound
  payloads and governance audit records.
- A third test exercises `StructuredEventAdapter` with a turn processor backed by the
  complete v3 RAR workflow, proving the non-WebXR adapter drives the same end-to-end
  runtime, policy journal, contracts, and State Manager commit path.

## Dependency-boundary verification

- `coordination/`, `runtime/`, `state/`, `policies/`, and `context/` import no
  `amxfl.domains`, `amxfl.agents`, or `amxfl.integration` modules.
- RAR domain modules import no `amxfl.integration` / WebXR adapters.
- `integration/environment.py` imports no domains, agents, or WebXR modules;
  `integration/webxr_v3.py` imports no domains or agents.
- The 2.0 `amxfl.integration` package exports remain unchanged; new v3 adapter APIs are
  imported from their new submodules.

## Test suite additions (28 P4 tests)

- `tests/v3/test_knowledge_service_p4.py` — **4 tests**: versioned retrieval/provenance
  and hashes, filters/min-relevance, explicit retriever/config errors, mapping query and
  policy evidence-bridge hash alignment.
- `tests/v3/test_rar_workflow_p4.py` — **16 tests** (including parametrized cases):
  end-to-end eight-step workflow with handoff/contract validation, policy journal
  content minimization, state proposal commit/rebuild, replay without agent re-execution;
  policy denial on answer leakage and missing evidence; layered policy-gate fail-closed
  cases (forbidden/unlisted action, missing context, unknown uncertainty, contextual
  escalation, answer leakage, missing evidence); second-turn state append/revision;
  malformed input rejection; invalid validation report and non-compliant evaluation
  rejection; unknown contract/capability fail-closed.
- `tests/v3/test_environment_adapters_p4.py` — **8 tests**: WebXR v3 shared contract,
  non-WebXR shared contract, non-WebXR adapter driving the end-to-end RAR workflow,
  typed-event/exception fail-closed handling, core dependency boundaries, adapter domain
  boundaries, RAR package isolation, and unchanged 2.0 integration exports.

## Verification (milestone P4)

- Full suite: `.venv/bin/python -m pytest -q` → **264 passed**
  (133 legacy + 33 P1 + 34 P2 + 36 P3 + 28 P4).
- `.venv/bin/ruff check` on all new P4 source and test modules → **clean**.
- `.venv/bin/mypy --strict` on new P4 source modules
  (`src/amxfl/context`, `src/amxfl/domains`, `src/amxfl/integration/environment.py`,
  `src/amxfl/integration/webxr_v3.py`) → **Success: no issues found in 10 source files**.
- Existing frozen manifests (`benchmarks/v1`, `benchmarks/v2`, `benchmarks/v3`,
  `legacy/SHA256SUMS`) verify unchanged.
- External baseline archive verifies at SHA-256
  `359ab6043e552aaf5d8bb43669d42ab400273c5f776658839d80cb280e69b4ad`.
- Existing 2.0 `src/amxfl/__init__.py`, facade, frozen trees, and legacy trees were not
  modified; no git repository was initialized and no commits were made.
- Pre-existing ruff findings in untouched 2.0 policy modules were left as-is to preserve
  the baseline.

## Explicitly deferred

- P5 E0–E4 comparative runs, model-backed suites, benchmark/fault experiment sweeps,
  ablations, performance profiling, release artifacts, and manuscript.
- Real provider/model or network calls; P4 uses only deterministic local inputs/mocks.
- Transport server implementations (WebSocket/FastAPI/HTTP server shells); P4 supplies
  the transport-neutral adapter ports, wrappers, and contract tests.
- Package version changes, top-level export changes, or 2.0 component removal/deprecation
  (deferred to release review per ADR-0004).
- Durable/cross-process adapters and storage; P4 uses in-memory/deterministic adapters.

## P4 review checks

1. Confirm the RAR domain package contains all eight capabilities behind versioned
   contracts and that the declarative eight-step workflow satisfies the P4 exit criterion
   end to end under the v3 runtime.
2. Confirm the policy gate fails closed on missing context/evidence/uncertainty,
   forbidden/unlisted actions, escalation, and leakage, and that only content-minimized
   verified decisions enter the policy audit journal.
3. Confirm state changes are proposed only by the outcome recorder and committed only by
   the State Manager with optimistic revision checks; verify replay does not re-execute
   agents and failed runs leave state unchanged.
4. Confirm `KnowledgeService` stays domain-neutral, carries typed provenance/hashes, and
   aligns with the P3 evidence bridge.
5. Confirm both WebXR and non-WebXR adapters pass the same shared contract suite with no
   core edits, no domain imports in generic adapter/core modules, and no secret/raw
   learner-content leakage in outputs or audits.
