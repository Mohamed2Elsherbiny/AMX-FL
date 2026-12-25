# M3 Implementation Record — Intelligence and Knowledge Services

**Date:** 2026-12-15  
**Scope:** Evidence-aware retrieval, specialized pedagogical agents, deterministic
equity monitoring, advisory pedagogical evaluation, and state enrichment.  
**Out of scope:** Versioned benchmark/metric v2 evaluation (M4), WebXR gateway and
release reconciliation (M5).

---

## 1. Knowledge services (`src/amxfl/knowledge/`)

| Module | Contents |
|---|---|
| `models.py` | Strict contracts: `RetrievalQuery`, `KnowledgeDocument`, `RetrievalResult` with versioned query/strategy/source metadata and timestamps. |
| `sources.py` | `KnowledgeSource` ABC plus deterministic `InMemoryKnowledgeSource` with exact metadata filtering and startup validation of source/document identity. |
| `strategies.py` | `RetrievalStrategy` ABC and configurable `TokenOverlapStrategy` (stopwords, minimum token length, bounded `[0,1]` coverage score). |
| `retrieval.py` | `Retriever` ABC and `EvidenceRetriever`: aggregates candidates across multiple sources, applies `min_relevance` and `top_k`, deterministic tie-breaking by `(source_id, document_id)`, and emits `EvidenceItem` records with full source attribution, rank, strategy/version, and retrieval timestamp. |
| `evaluation.py` | `evaluate_retrieval` with deterministic `precision`, `recall`, `hit_rate`, and `reciprocal_rank` against judged relevant evidence IDs. |

Retrieval evaluation is a standalone deterministic utility; it does not mutate
or replace frozen v1 analysis outputs.

---

## 2. Specialized agents (`src/amxfl/agents/`)

| Agent | Role | Contract / behavior |
|---|---|---|
| `RARModerator` | `moderator` | Provider-backed structured `SituationAssessment`. Recommends an intervention but never owns policy/control flow. |
| `LearningTutor` | `tutor` | Provider-backed structured `GeneratedResponse` constrained to the policy-selected intervention, criteria, constraints, and evidence context. |
| `PedagogicalEvaluator` | `pedagogical_evaluator` | Provider-backed advisory `PedagogicalEvaluation`. Deterministic validation remains authoritative; advisory output cannot bypass policy or response checks. |
| `EquityMonitor` | `equity_monitor` | Deterministic, no-provider agent computing versioned `EquityReport` (`equity_metric@2.0.0`) from observed learner turns only. |

Shared behavior:

- `agents/common.py` reads provider-neutral model settings (`model`,
  `temperature`, `max_tokens`) from `AgentConfig.parameters`, calls the configured
  `ModelProvider`, parses strict JSON, validates against the agent's Pydantic
  output schema, and returns explicit `AgentResponse` error envelopes for
  malformed output or provider errors. No hardcoded provider/model/endpoint.
- `agents/prompts.py` contains versioned prompt builders (`MODERATOR_PROMPT_VERSION`,
  `TUTOR_PROMPT_VERSION`, `EVALUATOR_PROMPT_VERSION`) and injects context,
  intervention definitions, constraints, equity summaries, and evidence.
- Equity metric fixes relative to v1: roster participants with zero turns remain
  in the denominator, silent participants are explicit, tutor turns are excluded,
  single-participant entropy is `None`, and metric version is recorded. v1 results
  are untouched.

---

## 3. State updates and orchestration integration

- `core/state_updates.py`:
  - `apply_learner_turn_update` records observed learner turns, increments
    `observed_response_count`, and attaches explicit uncertainty cues as
    `observed` provenance values. It never infers understanding.
  - `apply_group_participation_update` appends observed participation snapshots
    to group state with sorted keys and explicit provenance.
- `OrchestrationEngine` turn lifecycle additions:
  1. Learner turn and observed state update.
  2. If a `Retriever` is configured, retrieve evidence with a bounded timeout
     (`EngineConfig.retrieval_timeout_s`); merge caller-supplied evidence
     deterministically by `evidence_id`; record retrieval summary and trace step;
     publish `EVIDENCE_RETRIEVED`. Retrieval errors/timeouts fail closed with
     `retrieval_failed`, publish `RETRIEVAL_FAILED`, and never invoke agents.
  3. Optional `EquityMonitor` resolution/invocation before moderator assessment.
     Its report is added to agent context metadata, persisted as group
     participation state, recorded in trace/events, and exposed in
     `TurnResult.auxiliary_outputs`. A configured/registered monitor failure is
     explicit and blocks delivery; absence of a monitor is allowed.
  4. Deterministic policy evaluation now receives the merged evidence tuple.
  5. After deterministic response validation succeeds, optional
     `PedagogicalEvaluator` runs as an advisory check. Its result, including
     failures or noncompliance, is recorded in `auxiliary_outputs`, trace steps,
     and events; it does not override deterministic delivery decisions.
- `AMXFL` facade accepts an optional `retriever` and passes it to the engine.
- Engine configuration version is `0.2.0`; trace config hash includes retrieval,
  equity, evaluator, and timeout settings.

---

## 4. Exit criterion verification

M3 exit criterion: *different learner situations produce appropriately
differentiated interventions.*

The integration suite verifies that a direct-answer request yields
`rar.reflective_questioning` while an explicit confusion/misconception situation
yields `rar.misconception_correction` with the target misconception, alongside
observed learner uncertainty provenance. It also verifies retrieval-grounded
evidence requests, fail-closed retrieval failures/timeouts, equity enrichment
and persistence, explicit equity failures, and advisory evaluator success,
noncompliance, and failure paths.

---

## 5. Verification

- `python -m compileall src tests` passed.
- Full real `pytest` suite in the project `.venv`: **88 passed, 0 failed**
  (`pytest -q` and `python -m pytest -q`). `tests` subpackages and
  `pythonpath = ["."]` in `pyproject.toml` ensure `pytest` console-script
  invocations resolve `tests.helpers` without requiring editable install path
  tweaks.
- Frozen `benchmarks/v1` and `legacy` checksum manifests remain unchanged and pass.
- External baseline archive checksum remains valid.

---

## 6. Deferred work

- **M4:** versioned benchmark/metric v2 pipeline, corrected equity/statistics
  analyses, regression/robustness/ablation scenarios, reproducible reruns and
  reports.
- **M5:** WebXR gateway/adapter, auth/consent/retention governance, public API
  examples/release docs, manuscript/artifact reconciliation.
