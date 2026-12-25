# M1/M2 Implementation Record

**Date:** 2026-12-15  
**Scope:** Framework core (M1) and orchestration/policy governance (M2).  
**Out of scope:** Concrete intelligence/knowledge agents (M3), versioned benchmark/metric v2 evaluation (M4), WebXR integration (M5).

---

## 1. Repository state after baseline preservation

- Original repository state is preserved in the immutable external archive recorded in `docs/m0/BASELINE.md`.
- `benchmarks/v1/` contains frozen v1 datasets, responses, results, artifacts, `README.md`, and `SHA256SUMS`.
- `legacy/` contains frozen original scripts, VR chatroom PoC, legacy requirements, `README.md`, and `SHA256SUMS`.
- No v1 data, response records, results, artifacts, or manuscript files were modified.
- New framework code lives under `src/amxfl/`; tests live under `tests/`.

---

## 2. M1 — Framework core

Implemented in `src/amxfl/`:

| Module | Contents |
|---|---|
| `core/contracts.py` | `StrictModel` (extra fields forbidden, frozen), provenance/observed-vs-inferred `StateValue`, evidence, turns, agent config/capabilities, typed `AgentRequest`/`AgentResponse`, token usage, `GeneratedResponse`. |
| `core/errors.py` | Stable error hierarchy and `FailureCode` enum. |
| `core/state.py` | Typed `SessionState`, `LearnerState`, `GroupState` with schema version and provenance. |
| `core/store.py` | `SessionStore` protocol and locked in-memory implementation returning defensive copies. |
| `core/context.py` | Read-only `AgentContext` snapshot and `TurnRequest`/`TurnResult`. |
| `core/agent.py` | `BaseAgent` abstract contract: identity/version/capabilities/output schema, `execute`, `validate_output`, explicit error envelopes. |
| `core/registry.py` | `AgentRegistry` with duplicate rejection, role lookup, descriptors; core imports no concrete agents. |
| `core/events.py` | Typed async `EventBus` with deterministic handler order and explicit `EventPublishReport` failures. |
| `providers/base.py` | Provider-neutral completion contracts and typed errors (timeout, rate limit, auth, malformed, configuration). |
| `providers/fake.py` | Deterministic scripted fake provider for offline tests. |
| `providers/openai_compatible.py` | Configurable HTTP provider; base URL, key env var name, and model come from configuration; API key is never serialized or logged. |
| `amxfl/__init__.py` | Public package exports. |

Packaging is defined in `pyproject.toml` (`src/` layout, Pydantic v2 + PyYAML core, optional `http`/`dev` extras).

**M1 exit criterion:** an external `ExternalAgent` in `tests/contract/test_agent_contract.py` registers and executes through the core without any core edits.

---

## 3. M2 — Orchestration and policy governance

| Module | Responsibility |
|---|---|
| `policies/interventions.py` + `policies/catalog/rar_v1.yaml` | Versioned intervention taxonomy (`rar` v1.0.0, 8 interventions), unique/versioned entries, known-check and fallback validation, fallback-cycle rejection, deterministic `config_hash`. |
| `policies/models.py` | `SituationAssessment`, `PolicyContext`, `RuleOutcome`, `PolicyDecision` contracts. |
| `policies/rules.py` | Deterministic Python rules only: preconditions, role binding, answer-leakage requirement, evidence requirement, constraints. No LLM calls. |
| `policies/engine.py` | `PolicyEngine` with configurable rule registration; allow / deny / no-intervention decisions and fallback resolution. |
| `validation/models.py` | `CheckResult`, `ResponseValidationRequest`, `ResponseValidationReport`. |
| `validation/checks.py` | Deterministic checks: intended intervention, answer leakage, misconception targeting, evidence grounding, constraints. Answer-key absence is diagnostic/fail-closed. |
| `validation/validator.py` | Composite fail-closed validator; required check errors/missing checks/not-applicable never pass; verdict `pass`/`retry`/`fallback`/`block`. |
| `orchestration/recovery.py` | Deterministic `RecoveryPolicy`: bounded retry, schema repair, policy-approved fallback, or abort. |
| `orchestration/execution.py` | Bounded agent invocation with timeout and explicit conversion of exceptions/provider errors to `AgentResponse` errors. |
| `orchestration/engine.py` | `OrchestrationEngine`: per-session lock; observed learner turn update; moderator assessment with schema validation; deterministic policy selection; tutor generation; response validation; recovery/fallback loop; validated delivery; typed state update; structured events and decision trace. |
| `observability/tracing.py` | `TraceStep`/`DecisionTrace` schemas, canonical SHA-256 hashing, immutable step builder, in-memory and JSONL sinks. Raw learner/response text is not stored in traces (hashed only). |
| `framework.py` | Public `AMXFL` facade and `AMXFLSession` with `create_session(...)` and `await session.process(...)`. |

### Turn lifecycle

1. Lock session, load typed state, append observed learner turn, update observed response count, trace state step.
2. Resolve exactly one registered moderator (or configured agent id). Missing/ambiguous role fails explicitly.
3. Invoke moderator for `SituationAssessment`; parse with Pydantic. Invalid output triggers bounded schema repair and never reaches policy/control.
4. Evaluate deterministic policy on the recommended intervention. Denials follow policy-approved catalog fallbacks; exhaustion returns `held` with `policy_denied`, never a response.
5. If no intervention is required, return `no_intervention` without invoking the tutor.
6. Invoke tutor for the selected intervention; parse `GeneratedResponse`.
7. Run required response validation checks. Valid responses are delivered and appended to session/learner state. Invalid responses trigger retry/repair or policy-approved fallback; exhausted recovery returns explicit `held`/`failed` with no assistant response.
8. Finish and persist the decision trace (engine/policy/taxonomy versions, config hash, step hashes, outcome) for every outcome.

Decision trace and events never synthesize canned agent responses on failure, and provider/agent failures are represented as typed errors.

---

## 4. Minimal usage

```python
from amxfl import AMXFL, AgentConfig, AgentRegistry
# Register project-specific moderator and tutor agents that implement BaseAgent.
framework = AMXFL(registry=registry)
session = await framework.create_session(
    learning_objective="Solve 2x + 3 = 11",
    environment="collaborative",
    participant_ids=("student_01", "student_02"),
)
result = await session.process(
    learner_id="student_01",
    message="Can you just give me the answer?",
    answer_keys=("4",),
)
```

A response-generating agent returns output matching `GeneratedResponse` (`{"response_text": "..."}`). A moderator returns output matching `SituationAssessment`. Both are validated by the orchestrator before control flow/delivery.

---

## 5. Tests and local verification

The test suite is network-free and covers:

- M1: schema strictness/provenance, state/store isolation, event ordering/failure reporting, registry/agent contract, fake and OpenAI-compatible provider mapping (mock HTTP), external agent contract.
- M2: catalog validation/golden hash, policy allow/deny/no-intervention, validator fixture matrix, fail-closed check errors, recovery policy paths, complete orchestration lifecycle, policy denial fallback, timeout/retry, non-retryable abort, malformed schema repair, validation fallback, exhausted fallback `held`, missing role, concurrent session isolation, tracing sinks/redaction, frozen v1/legacy checksum integrity.

Standard developer command (after installing dev extras):

```bash
python -m pip install -e ".[dev]"
pytest
```

**Environment note:** the audit shell used for this implementation had no `pytest`/`pip` installation and no network access. The full suite was therefore executed offline with the real Pydantic runtime from the local uv cache through a minimal test-runner shim; all 57 test cases passed. `python -m compileall src tests` also passed. Re-run with genuine `pytest` in a normal development environment before release.

---

## 6. Deferred work

- **M3:** concrete RAR moderator/tutor/evaluator/equity implementations, retrieval/evidence services, richer learner/group state inference, adaptive scaffolding.
- **M4:** versioned benchmark/metric v2, fixed equity/statistics calculations, missing-judge/imputation policy, confidence intervals, sensitivity analyses, latency/cost analysis, reproducible reruns. Legacy v1 scripts/results are untouched.
- **M5:** WebXR gateway/adapter, reconnect/concurrency-safe server, governance/auth/retention/consent policy for learner data, docs/examples, release metadata, README/artifact reconciliation.
