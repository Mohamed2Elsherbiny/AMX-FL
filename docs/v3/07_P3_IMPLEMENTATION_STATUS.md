# P3 Implementation Status — Layered Policies, Decision Records, Explanations, and Adaptation

**Status:** Implemented for review  
**Date:** 2026-12-20  
**Scope:** Approved P3 slice only. Deterministic inputs/mock policy fixtures only; no real
model/provider wiring, no network, no P4 RAR/WebXR migration, and no P5 experiments.

Existing 2.0 `src/amxfl/policies/{engine,rules,models,interventions}.py` remain unchanged
and keep their original behavior. P3 is an additive layered subsystem under the same
package, and the existing `AMXFL()` facade still uses the 2.0 `PolicyEngine`.

## Implemented modules

| Path | Contents |
|---|---|
| `src/amxfl/policies/layered.py` | Immutable P3 contracts: `StaticPolicy`, `ContextualPolicy`, `ContextCondition`, `AdaptivePolicy`, `AdaptiveCandidate`, `LayeredPolicy`, `PolicyEvaluationInput`, `UncertaintyInfo`, `PolicyContextRef`, `EvidenceReference`, `RuleOutcomeRecord`, `ActionAlternative`, `PolicyDecisionRecord`, `PolicyEvaluationReport`, `PolicyCandidate`, `PolicyVersionRecord`, and typed `PolicyError` hierarchy. |
| `src/amxfl/policies/evaluator.py` | `LayeredPolicyEvaluator`: fixed-order fail-closed evaluation (version resolution → static → contextual → adaptive), per-rule outcome recording, uncertainty-aware hold, adaptive selection only among requested actions inside the static ceiling and contextual restrictions, and deterministic decision IDs. |
| `src/amxfl/policies/explanation.py` | `derive_explanation`, `with_explanation`, `verify_explanation`, `explanation_hash`: explanation derived purely from the decision record fields; tamper-evident; model rationale excluded and kept as supplemental metadata only. |
| `src/amxfl/policies/registry.py` | `PolicyRegistry`: immutable version store, exact-version/active-version lookup, deterministic version ordering, candidate promotion bound to a reviewed evaluation report + explicit approval, and rollback to a prior approved version without deleting history. |
| `src/amxfl/policies/audit.py` | Content-minimized `policy_decision_journal_draft` adapter (`POLICY_DECISION` journal payloads carry hashes/IDs/versions only), `verify_policy_decision_record`, and async `PolicyDecisionService` that evaluates, verifies the derived explanation, and journals before returning. |
| `src/amxfl/policies/bridge.py` | `policy_input_from_context` / `evidence_content_hash`: bridge from P2 `ScopedContext` revision refs and `EvidenceItem` provenance into P3 inputs without copying raw evidence into traces. |
| `src/amxfl/policies/__init__.py` | Additive exports of the P3 models, evaluator, registry, explanation, and audit helpers. |
| `tests/v3/test_policy_layers_p3.py` | 36 P3 tests (see below). |

## Layer semantics implemented

1. **Static (non-negotiable):** action prohibition, permission ceiling
   (`allowed_actions`), forbidden scopes, required context fields, evidence requirement,
   and answer-leakage checks. Any blocking failure denies and short-circuits higher
   layers; higher layers are recorded as skipped and cannot override it.
2. **Contextual:** deterministic conditions over dotted typed-context paths using a
   closed comparison operator set (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`,
   `exists`, `absent`, `is_true`, `is_false`) with declared `deny`/`hold`/`escalate`
   effects and optional action/scoped restrictions. Missing required inputs or evaluation
   errors fail closed to `hold`.
3. **Adaptive:** selects among **already-permitted** actions using declared utility,
   evidence requirements, optional minimum confidence, a configured uncertainty threshold,
   and an explicit tie-break. Candidates that are unrequested, outside the static ceiling,
   restricted by contextual policy, missing required evidence, or under-confident are
   rejected and recorded as alternatives. If no candidate is eligible, or uncertainty is
   missing/unknown/above threshold, evaluation holds rather than guessing.
4. **Explicit disable:** `AdaptivePolicy.enabled = False` keeps the static and contextual
   gates and skips adaptive selection, supporting the E3 vs E4 ablation shape later.

## Decision record and explanation coverage

Every evaluation returns a `PolicyDecisionRecord` containing:

- `decision_id` (deterministic for fixed inputs/version), `run_id`, `task_id`,
  `policy_id`, bundle/policy version, per-layer versions, config hash, input hash;
- context revision refs and content-minimized evidence refs;
- every rule outcome with layer, rule id/version, status (`pass`/`fail`/`skip`/`error`),
  code, message, and blocking flag;
- all considered candidate actions with `selected`/`rejected`/`considered` status, reason,
  and utility;
- explicit `UncertaintyInfo` (`known`, value, calibration source) or explicit unknown;
- selected action, final outcome (`allow`/`deny`/`hold`/`escalate`), reason code,
  configurable downstream transition label, and optional supplemental rationale;
- derived `explanation` and `explanation_hash`, recomputable from the record alone via
  `verify_explanation` (tampering with text, decision, selected action, or downstream
  transition is detected).

## Adaptation lifecycle

- Promotion accepts only a `PolicyCandidate` whose bound `PolicyEvaluationReport`
  recommends `promote`, whose `candidate_hash` equals the candidate artifact hash, whose
  target version is new and strictly greater than the active version, and whose approval
  identifiers are non-empty.
- Promotion creates a new immutable `LayeredPolicy` version and appends a
  `PolicyVersionRecord` with candidate/report/diff hashes and approval identity.
- Rollback selects an earlier approved version and appends a rollback record; history is
  retained. Forward "rollback" is rejected.
- Evaluation requires an explicit policy version on each request, so a run pinned to a
  version is unaffected by later registry changes. The evaluator has no method to mutate
  a policy or the registry.

## Test suite additions (`tests/v3/test_policy_layers_p3.py`, 36 tests)

- Static fail-closed behavior and override prevention (forbidden action, permission
  ceiling, forbidden scope, evidence, leakage unknown/leaked, required context fields).
- Contextual conditions and effects (deny/hold/escalate), false conditions, required
  missing input, optional missing input, type-error hold, action restriction narrowing.
- Adaptive selection, deterministic tie-break, attempted invention/unrequested action,
  evidence requirements, missing/unknown uncertainty, threshold boundary, min-confidence
  fail-closed behavior, disabled adaptive layer, required adaptive inputs.
- Missing/unknown/mismatched policy version fail-closed paths.
- Explanation reproducibility, tamper detection, supplemental rationale isolation,
  deterministic evaluation, seed scoping, downstream transition inclusion.
- Registry immutability, duplicate/unknown rejection, reviewed promotion, rollback,
  history retention, approval/candidate binding, version ordering.
- Content-minimized journaling, replay fingerprint matching, journal chain verification,
  and `PolicyDecisionService` evaluate→verify→journal flow.
- P2 scoped-context/evidence-provenance bridge test (revision refs, redaction, evidence
  content hashing, evaluation through the bridge).

## Verification (milestone P3)

- Full suite: `.venv/bin/python -m pytest -q` → **236 passed**
  (133 legacy + 33 P1 + 34 P2 + 36 P3).
- `.venv/bin/ruff check` on all P3 modules and the P3 test file → **clean**.
- `.venv/bin/mypy --strict` on all P3 modules →
  **Success: no issues found in 7 source files**.
- Existing frozen manifests (`benchmarks/v1`, `v2`, `v3`, `legacy`) verify unchanged.
- External baseline archive verifies at SHA-256
  `359ab6043e552aaf5d8bb43669d42ab400273c5f776658839d80cb280e69b4ad`.
- Existing 2.0 `policies/engine.py`, `rules.py`, `models.py`, `interventions.py`,
  `AMXFL()` facade, frozen trees, and package metadata were not modified; no git
  repository was initialized and no commits were made.
- Pre-existing ruff findings in the untouched 2.0 `policies/engine.py` and
  `policies/interventions.py` were left as-is to preserve the baseline.

## Explicitly deferred

- Supervisor wiring of P3 decisions into per-step dispatch/short-circuit transitions and
  end-to-end policy-aware replay manifests (P3 subsystem returns records and a journal
  service now; supervisor integration is additive follow-up work).
- P4 RAR capability/workflow migration, WebXR/knowledge-service adapters, and a second
  non-WebXR domain adapter.
- P5 E0–E4 comparative runs, model-backed suites, ablations, profiling, and manuscript.

## P3 review checks

1. Confirm the layer ordering, static non-override rule, and fail-closed semantics for
   missing version/input/uncertainty match the intended policy contract.
2. Confirm adaptive selection is acceptably bounded to requested actions within the static
   ceiling and contextual restrictions, with alternatives and reasons recorded.
3. Confirm the decision-record fields and deterministic explanation are sufficient for
   structural explanation coverage and replay checks.
4. Confirm promotion/rollback semantics (explicit approval, immutable versions, retained
   history) match the adaptation process.
