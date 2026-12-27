# AMX-FL / RAR 2.0 — M0 Repository Audit, Migration Matrix, and M1/M2 Specification

**Audit date:** 2026-12-15  
**Repository audited:** `VRChat-main` workspace snapshot (not a git repository at audit time)  
**Milestone:** M0 — repository audit and baseline preservation  
**Note:** This is a historical audit of the pre-restructuring repository snapshot; paths such as `code/` and `release_drafts/` refer to that snapshot and are not part of the current layout.  
**Scope:** Read-only source inspection and data verification. No source, benchmark configuration, metric, data, or artifact was modified.

---

## 1. Repository and Architecture Audit

### 1.1 Inventory

| Path | Lines | Actual role | Key observations |
|---|---:|---|---|
| `code/vr_chatroom/server.py` | 111 | FastAPI/WebSocket/A-Frame entry point | Global in-memory `kernel`, `ROOM`, `TRANSCRIPT`; each chat message spawns an unserialized `asyncio.create_task(run_agents())`; last 8 transcript entries sent to moderator; moderator/tutor/evaluator called sequentially; no policy engine, auth, validation, or retention control. |
| `code/vr_chatroom/kernel.py` | 72 | In-memory RAIOS-style store | Loads `RM/RKB/RDL/RAR/RO.yaml` when available; **no save/write method** despite docstring/paper persistence claims; no schema validation, trace correlation, learner/session IDs, timestamps on knowledge/artifacts, or retention policy. |
| `code/vr_chatroom/agents/base_agent.py` | 16 | Abstract base | `RAIOSAgent` only stores `kernel` and declares sync `run(**kwargs)`; no typed contracts, capabilities, versioning, timeouts, or validation. |
| `code/vr_chatroom/agents/rar_moderator.py` | 140 | PoC RAR moderator | Heuristic `_plan`, static `_retrieve`, one LLM `_reason` call, hardcoded `_reflect`; commits decisions as `"Validated"` without validation; silent canned fallback on missing key/error. Diverges from benchmark RAR. |
| `code/vr_chatroom/agents/evaluator.py` | 114 | 5-criteria evaluator + entropy metric | Implements `shannon_entropy` and `token_weighted_entropy`; silent fallback to canned scores; direct `json.loads`; edge-case bugs in equity metric; counts `TUTOR` messages in live evaluation. |
| `code/vr_chatroom/agents/vr_tutor.py` | 37 | Avatar renderer | Copies intervention fields into an avatar message and writes a kernel decision; TTS is browser `speechSynthesis` in `static/index.html`, not in Python. |
| `code/vr_chatroom/static/index.html` | 87 | A-Frame/WebXR frontend | Prework modal, A-Frame scene, WebSocket chat join/send, avatar/evaluation display, browser TTS via `speechSynthesis`. |
| `code/scripts/_repo_paths.py` | 26 | Path resolver | Walks upward for `data/` + `paper/`; used by all scripts. |
| `code/scripts/prepare_benchmark.py` | 134 | MathDial → MRBench-style sample | Parses `|EOM|` dialogue, cuts at first substantive student turn, attaches next teacher turn as `reference_tutor_response`; deterministic `random.Random(42)` shuffle, sample size 100; uses `qid` only as ID. |
| `code/scripts/run_benchmark.py` | 472 | Live benchmark runner | Runs `rar_tutor` (plan/reason/reflect LLM calls + local retrieve), `baseline_tutor` (1 LLM call), and 3 sequential judge panels; writes `data/benchmark_responses.json` after each record and `artifacts/14-benchmark-results.md` at end. Hardcoded Groq endpoint/models and inline prompts. |
| `code/scripts/compute_stats.py` | 240 | Statistical analysis | DAMR, Wilson 95% CIs, exact McNemar, pairwise Cohen κ, Krippendorff α; writes `data/results/stats_summary.json` and `artifacts/15-statistics.md`. |
| `code/scripts/multiparty_stress_test.py` | 214 | Synthetic equity stress-test | 50 deterministic synthetic 4-party transcripts (seed 2025), threshold `H_THRESHOLD=0.85`, invites lowest-token contributor, appends stipulated substantive reply, recomputes `H_norm`. Writes results JSON/artifact 16. |
| `code/scripts/latency_from_records.py` | 69 | Offline latency recovery | Keeps RAR runs where plan/reason/reflect each ≤3000 ms; retains 5/42 records; writes `data/results/latency_results.json` and artifact 17. |
| `code/scripts/latency_profile.py` | 84 | Live latency profiler (duplicate) | Imports `run_benchmark.py`, runs 8 items, threshold 8000 ms; writes same output paths; undocumented in README. |
| `data/mathdial_test.csv` | — | MathDial test split | 599 rows, 394 unique `qid`; columns include `qid`, `scenario`, `question`, `ground_truth`, `student_incorrect_solution`, `student_profile`, `conversation`, etc. |
| `data/mrbench_sample.json` | — | Deterministic benchmark sample | 100 records, 88 unique `qid`; fields: `qid`, `problem`, `reference_solution`, `student_incorrect_solution`, `history`, `reference_tutor_response`. No stable `instance_id`; `scenario` is not carried through. |
| `data/benchmark_responses.json` | — | Raw responses + judge labels | 42 records, 41 unique `qid` (indices 33–34 share `qid=6000063` but are distinct dialogues); 2 baseline records have missing judge label blocks (index 24: one judge all 8 dims empty; index 41: two judges all 8 dims empty). |
| `data/results/*.json`, `artifacts/*.md` | — | Derived outputs | `stats_summary.json`/artifact 15 and `latency_results.json`/artifact 17 match (n=42; n_clean=5); `multiparty_results.json`/artifact 16 match; **artifact 14 is stale** (n=2, RAR 100.0 vs baseline 87.5). |
| `paper/` | — | Manuscript, PDF, bibliography, Springer class files | Claim set under separate publication audit; contains claims mismatching code/data (persistent kernel, three-judge consensus, sample counts). |
| `release_drafts/` | — | Unapplied metadata/draft files | `.env.example`, `Makefile`, `codemeta.json`, CFF drafts, `DATA_PROVENANCE.md`; not integrated into package or repository yet. |

**Missing engineering scaffolding:** no `pyproject.toml`, package tests, CI, lockfile, type checking/linting config, `.env.example` at root, `docs/`, git history/tags, or reproducible prompt/model/dataset manifests. Environment check: `numpy`, `scipy`, `httpx`, `python-dotenv`, `fastapi`, `pytest`, `pydantic` are not installed in the audit shell; only `pyyaml` was importable, so execution-based reproduction was limited to read-only standard-library inspection.

### 1.2 Actual control and communication flows

#### A. Benchmark RAR (`run_benchmark.py::rar_tutor`)

```
mrbench_sample.json instance
  ├─ PLAN: one user prompt → free text → _extract_goal() substring match over VALID_GOALS; default "locate_mistake"
  ├─ RETRIEVE: local dict of 5 goal → strategy strings (no provenance/relevance/evidence IDs)
  ├─ REASON: system+user prompt (problem, reference answer "NEVER reveal", history, goal, strategy) → draft
  ├─ REFLECT: single prompt critiques draft on 4 criteria and returns final turn only; empty output falls back to draft
  └─ Return {goal, strategy, draft, response, latency_ms{plan,retrieve,reason,reflect,total}}
```

- Per record the runner additionally calls `baseline_tutor` (1 call) and 3 judges × 1 call each on both RAR and baseline (6 calls): **10 sequential LLM calls per record**, plus `time.sleep(1.0)`.
- `_chat` retries any exception up to 6 times with linear backoff `2*(attempt+1)` seconds; honors `Retry-After` on HTTP 429; `httpx.Client(timeout=90)`. No explicit missing-key preflight (empty bearer key is retried).
- REFLECT output is **not validated** against answer leakage, grounding, or intended intervention; the same generator model critiques itself; no record of whether the draft changed.
- Resume checkpoint keyed by `qid`; `done_qids` initialized from existing records and **never updated inside the loop**. Duplicate `qid` in the sample (88 unique of 100) or in records (41 unique of 42) makes resume behavior non-equivalent to a fresh run.

#### B. PoC VR chatroom (`server.py` + `agents/`)

```
WebSocket chat message
  → append to global TRANSCRIPT
  → broadcast chat
  → asyncio.create_task(run_agents())        [unserialized; tasks can interleave]
      → last 8 transcript messages formatted "Name: text"
      → RARModerator.generate_intervention()
          PLAN: heuristics on raw transcript:
            - no "?" and <20 words → "define_concept"
            - transcript.split("User") > 6 → "balance_participation"  [broken: server uses arbitrary names; case-sensitive]
            - "maybe"/"i think" → "deepen_inquiry"
            - default "define_concept"
          RETRIEVE: static dict of 3 goal → bibliography/prompt strings
          REASON: if no GROQ_API_KEY → canned fallback; else single prompt asks JSON
                  {text, reason, summary, role_instruction, next_task};
                  direct json.loads; missing keys default ""; any exception → silent canned fallback
          REFLECT: hardcoded relevance (4/5), equity_impact (3/4), adaptation string;
                   does not inspect the intervention
          KERNEL: append_decision(validation_status="Validated", confidence=4/5)
                  + add_knowledge(...)
      → XRTutor.render(intervention) → copies fields, kernel decision "Validated" confidence 85
      → broadcast avatar message
      → append TUTOR turn to TRANSCRIPT
      → PedagogicalEvaluator.evaluate(TRANSCRIPT)
          turn entropy + token-weighted entropy over entire TRANSCRIPT (includes TUTOR turns)
          LLM 5-criteria scoring (direct json.loads); missing key/error → canned 3/3/3/3/3 fallback
          kernel decision "Validated" confidence 75
      → broadcast evaluation
```

- Agents own control flow and write directly to the kernel; no orchestration engine, policy engine, intervention taxonomy, response validator, retry/timeout policy, or trace IDs.
- `_llm` calls use `httpx.AsyncClient(timeout=30.0)` with no retries and no structured error reporting; exceptions are swallowed and replaced by canned outputs.
- There is no learner/session isolation: one global transcript/room per process; no auth, message validation, consent, retention cap, or deletion path.

### 1.3 Retrieval, prompts, and provider coupling

- **Retrieval in benchmark:** 5 hardcoded goal→strategy strings; no source IDs, source types, relevance scores, timestamps, provenance, or retrieval evaluation.
- **Retrieval in PoC:** 3 hardcoded goal→string lists (Sweller 1988, Wood et al. 1976, equity prompt, scaffolding technique); citations are display strings, not grounded evidence items.
- **Prompt management:** all prompts/instructions are inline string literals in `run_benchmark.py`, `rar_moderator.py`, and `evaluator.py`; no prompt IDs, versions, hashes, or config files. Temperature/max_tokens are inline; model IDs are module constants or env default `qwen/qwen3.8-27b` (PoC) vs `openai/gpt-oss-120b` (benchmark generator and one judge).
- **Provider coupling:** hardcoded `https://api.groq.com/openai/v1/chat/completions`; `GROQ_API_KEY` read directly. No provider interface, no provider fallback, no response schema enforcement, no usage/cost accounting.

### 1.4 State and kernel

`Kernel` stores five dicts (`rm`, `rkb`, `rdl`, `rar`, `ro`) and provides `append_decision`, `register_artifact`, `add_knowledge`, `summary`. Loads YAML if `pyyaml` is present; **never writes**. There is no typed state model, observed/inferred distinction, session/learner/group separation, provenance, trace correlation, idempotency, atomic persistence, or data-retention rule. `append_decision` assigns `RDL-001`-style IDs and a timestamp; `add_knowledge`/`register_artifact` do not timestamp.

### 1.5 Evaluation and statistical audit

1. **Instance identity and counts:** `prepare_benchmark.py` keys instances only by MathDial `qid`, which identifies a problem not a dialogue row (`scenario` differs). `mrbench_sample.json` has 100 rows / 88 unique qids; `benchmark_responses.json` has 42 rows / 41 unique qids. `run_benchmark.py` resume skips by `qid` and never updates `done_qids`; a crash between duplicate-qid rows can drop records, and resumed runs can diverge from fresh runs.
2. **Judge panel / consensus:** 3 judges are called sequentially; `parse_labels` accepts any JSON-ish object, defaults missing/invalid labels to `""`, and does not validate against the taxonomy. `majority_label` votes only over non-empty labels with tie-break to primary judge, with no minimum quorum. Records 24 and 41 (baseline) lack full/partial judge blocks, yet paper/README claim “three-judge consensus” and `compute_stats.py` computes consensus without disclosing judge count.
3. **Statistical implementation issues:** `cohen_kappa` passes `""` for missing labels, treating missing as a real category (inflates/distorts agreement); degenerate single-category κ returns `1.0`; Krippendorff α converts `""` to `None` (inconsistent handling); no per-pair n, confidence interval, or sensitivity analysis; `n=42` includes records with missing consensus labels as failures; 8 dimensions have no multiplicity discussion; `compute_stats.py` docstring says n=41 and wrong output path; `numpy`/`scipy` unavailable in audit environment.
4. **Data/results inconsistencies:** `stats_summary.json` and artifact 15 agree: n=42; not revealing 9.5→100.0 (p≈7.28e-12), guidance 83.3→100.0 (p=0.015625), actionability 85.7→100.0 (p=0.03125), mean DAMR 78.0→96.1, mean κ=0.603, α=0.920. README reports stale n=41 values (9.8→100, 85.4→100, 87.8→100, mean 79.6→96.0, κ=0.49). **Artifact 14 is stale n=2** (RAR 100.0, baseline 87.5) and contradicts current records.
5. **Equity metric defects:** `shannon_entropy([w])` returns `1.0` (single observed speaker = perfect equity) instead of `0.0` when multiple participants exist; `token_weighted_entropy` only includes names that actually appear in messages, so even when `participants=` is passed, a silent/zero-token participant is omitted from the denominator `N`. In an in-memory reproduction of the 50 synthetic groups, **18/50 groups have at least one zero-token participant**; on those groups the buggy denominator yields mean H ≈ 0.749 vs ≈ 0.579 with the full 4-participant roster. In live `PedagogicalEvaluator.evaluate`, `TRANSCRIPT` includes `TUTOR` turns, so tutor messages are counted in learner participation equity. Any fix must be released as a new metric version with before/after reporting, not silently overwritten.
6. **Stale/buggy references:** `multiparty_results.json` has `n_intervened=44`, `n_improved=40`, mean before 0.669, after 0.754, delta +0.085; the artifact correctly notes synthetic transcripts with stipulated invited reply (mechanism test, not learner-effect evidence), but the metric bug above affects the denominator. `latency_results.json` has n_clean=5 of 42 at 3000 ms threshold (mean total 3970.1 ms; median 3874.9; SD 455.7); untrimmed latency median is ~14.6 s and max ~464.6 s due to backoff; `latency_profile.py` duplicates with 8000 ms threshold and same output paths; neither reports p95, judge latency, or cost despite E5 goals.
7. **Data governance:** live PoC stores unbounded global transcript and forwards message content to a hosted third-party API; no consent/retention/redaction/deletion policy; benchmark data is MathDial-derived (public educational dataset) but provenance/license metadata is only in `release_drafts/`, not applied.

### 1.6 Technical debt summary (priority order)

**P0 — correctness/trust blockers**
- Two divergent RAR implementations (`run_benchmark.py::rar_tutor` vs `agents/rar_moderator.py`) and two prompt sets; no single framework implementation.
- No orchestration/policy/validation boundary; agents write kernel decisions labeled `"Validated"` without validation.
- Silent error swallowing/canned fallbacks in PoC; background task exceptions unobserved in `server.py`; no provider retry/timeout policy in PoC.
- Kernel does not persist despite paper's “persistent research kernel” claim; no trace IDs or typed state.
- Benchmark instance identity (`qid`) collisions and broken resume bookkeeping; missing judge labels/consensus quorum; κ missing-label handling; stale artifact 14 and stale README numbers.
- Equity metric edge-case/denominator bugs and live tutor-inclusion bug; metric versioning required.
- Hardcoded single provider/model/endpoint and inline unversioned prompts.
- No `pyproject.toml`, tests, CI, lockfile, `.env.example` at root, or git baseline.

**P1 — research validity/engineering hardening**
- Latency post-hoc n=5/3 s threshold, duplicate profiler with 8 s threshold, no p95/cost; manuscript/README disclosures.
- Synthetic equity mechanism test interpretation and fixed threshold 0.85; rerun under corrected metric as versioned analysis.
- `_plan` broken speaker-name parsing; `_retrieve` static non-provenanced strings; `prepare_benchmark` missing `scenario`/row hash/`instance_id` plus unused `student_incorrect_solution` context.
- Server global state/concurrency races, no auth/validation/retention governance; external CDN dependencies.
- Prompt/model/dataset manifests, config hashes, seeds, raw error/latency/cost metadata.

**P2 — packaging/release**
- Packaging/docs/examples/release workflow, WebXR reconnection via adapter, manuscript reconciliation, reproducibility archive.

### 1.7 Reproducibility baseline status

- No git repository exists, so no baseline tag or commit hash can be recorded yet. Before M1 edits, preserve an immutable snapshot (initialize git per approved identity or archive with SHA-256 manifest) and keep `data/`, v1 benchmark configs, v1 metrics, and `paper/` untouched except through versioned changes.
- Existing non-API outputs that could be verified from JSON/artifacts match as listed; `compute_stats.py` and `multiparty_stress_test.py` were not executed because dependencies (`numpy`, `scipy`, `httpx`) are absent in this shell. Running them after installing deps must be done in a controlled copy when producing new versioned outputs.

---

## 2. Component Migration Matrix

| Existing component | Current role | Decision | Target destination | Rationale / required action |
|---|---|---|---|---|
| `data/mathdial_test.csv` | Upstream MathDial split | **retain** | `benchmarks/datasets/mathdial_test.csv` (immutable) | Keep exact file + checksum + attribution/license provenance (CC BY 4.0); do not rewrite. |
| `data/mrbench_sample.json` (v1) | 100-item benchmark sample | **retain** | `benchmarks/v1/mrbench_sample.json` (immutable) | Preserve historical sample; create new versioned v2 with `instance_id`, `scenario`, row hash instead of overwriting. |
| `data/benchmark_responses.json` (v1) | Raw v1 responses/judges | **retain** | `benchmarks/v1/benchmark_responses.json` (immutable) | Historical evidence; annotate known missing labels/duplicate qid; never mutate in place. |
| `data/results/*.json`, `artifacts/*.md` | v1 derived outputs | **retain** | `benchmarks/v1/results/` + `artifacts/v1/`; regenerate artifact 14 separately as v1 reconciliation | Preserve as baseline; stale artifact 14 must not be treated as current. New metric/stat versions write to versioned paths. |
| `paper/`, `LICENSE`, `CITATION.cff`, `README.md` | Publication artifacts/docs | **retain** (freeze baseline; edit separately) | `paper/`, final release docs | Do not modify in M1/M2; reconcile claims after framework/experiments provide facts (M5/release audit). |
| `code/scripts/prepare_benchmark.py::parse_conversation` | Dialogue parser | **retain/refactor** | `amxfl/evaluation/datasets/mathdial.py` | Preserve parsing behavior with golden tests; move under package, no `sys.path` hacks; add provenance/version metadata. |
| `code/scripts/prepare_benchmark.py` (instance builder/sampler) | Builds sample | **refactor** | `amxfl/evaluation/datasets/mrbench.py` + versioned CLI | Add stable `instance_id = sha256(qid|scenario|conversation hash)`, retain `scenario`, record source row index; emit v2 manifest; keep v1 sample immutable. |
| `code/scripts/run_benchmark.py::rar_tutor` | Benchmark RAR loop | **merge** | Single framework RAR pipeline (M3 agents + M2 orchestration) with versioned legacy prompt policy | Eliminate duplicate RAR algorithms; preserve exact prompt texts/params as versioned config (`rar-legacy-1.0`) and add parity tests against recorded outputs before claiming equivalence. |
| `code/scripts/run_benchmark.py::baseline_tutor` | Plain LLM baseline | **refactor** | `amxfl/evaluation/baselines/plain_tutor.py` (versioned prompt/config) | Preserve as reproducible E2/E3 baseline with prompt hash/model/seed metadata. |
| `code/scripts/run_benchmark.py::JUDGE_SYSTEM`, `judge_*`, `parse_labels`, `majority_label`, `consensus_labels` | LLM judge panel | **refactor** | `amxfl/evaluation/judging/` with Pydantic label schema, quorum/min-judge policy, explicit missing-label status | Validate labels against allowed taxonomy; run judges concurrently with timeout/retry metadata; never silently fall back to 1 judge; record per-judge raw parsed output and errors. |
| `code/scripts/run_benchmark.py::run`, checkpointing, `write_results` | Benchmark runner/report | **refactor** | `amxfl/evaluation/benchmark.py` + versioned configs/reports | Checkpoint by `instance_id`; update done-set; record git/package version, prompt/model/config hashes, seeds, timestamps; move stale report generation out of data path. |
| `code/scripts/compute_stats.py` | Statistics/IRR | **refactor** | `amxfl/evaluation/metrics/statistics.py` + tests | Keep Wilson/McNemar logic; fix κ missing-value handling, degenerate κ, per-pair n, add sensitivity analysis for repeated problems/missing judges; expose metric/config version; fix docstrings. |
| `code/scripts/multiparty_stress_test.py` | Synthetic equity stress-test | **refactor** | `amxfl/evaluation/scenarios/equity_stress.py` (M4) using `EquityMonitor` metric | Remove `sys.path` hack; seed/config explicit; use corrected versioned metric; keep explicit “mechanism simulation, stipulated response” wording. |
| `code/scripts/latency_from_records.py` | Offline latency reporter | **merge** | `amxfl/evaluation/performance/latency.py` + one versioned CLI/report | One owner of `latency_results.json`; name selection rules (`unthrottled_3s_v1`, configurable); add p50/p95, n, failure/timeout/cost fields; document threshold. |
| `code/scripts/latency_profile.py` | Duplicate live latency writer | **remove** (after merging any needed live-run harness) | Removed; single versioned latency module owns outputs | Duplicate writer with different 8000 ms threshold and same output paths; undocumented in README and conflicts with artifact 17. |
| `code/scripts/_repo_paths.py` | Script path helper | **replace** | package resources/config paths in `amxfl` + script CLI config | Package must not depend on repo layout; evaluation scripts resolve paths via explicit config/args. |
| `code/vr_chatroom/kernel.py` | In-memory RAIOS kernel | **merge** | `amxfl/observability/tracing.py` (`DecisionTrace`/`TraceSink`) + state store interfaces | Retain concepts (RDL decisions, RKB knowledge, artifacts, IDs) but rebuild as typed, versioned, append-only trace/state with persistence adapter; explicitly fix/retract “persistent” claim until real persistence exists. |
| `code/vr_chatroom/agents/base_agent.py::RAIOSAgent` | Base agent | **replace** | `amxfl/core/agent.py::BaseAgent` | Async typed contracts, version/capabilities, output schema, timeouts, no direct kernel control. |
| `code/vr_chatroom/agents/rar_moderator.py` | PoC RAR moderator | **replace** | `amxfl/agents/moderator.py::RARModerator` (M3) + shared RAR stages | Split plan/retrieve/reason/reflect into contract-bound stages; remove broken `_plan` heuristics/hardcoded `_reflect`; fallback must be explicit validated fallback, not silent canned response. |
| `code/vr_chatroom/agents/evaluator.py` | Evaluator agent + equity metric | **refactor/replace** | Metric → `amxfl/agents/equity.py` or `evaluation/metrics/equity.py` versioned; agent → `PedagogicalEvaluator` (M3) | Fix entropy single-speaker/roster/tutor issues under new metric version `equity_metric@2.0`; separate deterministic metric from LLM assessment; validate JSON; no silent canned “Validated” evaluation. |
| `code/vr_chatroom/agents/vr_tutor.py` | Avatar renderer + kernel writer | **replace** | `LearningTutor` agent (M3) + `integrations/webxr/renderer.py` (M5) | Agent should generate/validate tutor response; rendering is environment adapter; remove kernel side effects. |
| `code/vr_chatroom/server.py` | Monolithic FastAPI server | **refactor** | `integrations/webxr/server.py` (M5) | Thin gateway over `AMXFL` public API; per-session manager, input validation, auth/consent/retention hooks; no direct agent wiring or global transcript. |
| `code/vr_chatroom/static/index.html` | WebXR frontend | **retain** | `integrations/webxr/static/index.html` (M5) | Preserve A-Frame scene/TTS UI; clean up external CDN pinning, error display, and session wiring during M5. |
| `release_drafts/` | Unapplied metadata drafts | **merge** (defer) | Apply selected items in M5/release workflow | Review `.env.example`, provenance, Makefile, CFF; exclude internal audit drafts from public archive. |
| Tests/CI/packaging | Absent | **replace/add** | `pyproject.toml`, `tests/`, `.github/workflows/` | Build in M1; offline tests only; no live API calls in CI. |

---

## 3. M1/M2 Implementation Specification

### 3.1 Target package layout (M1–M2 subset)

```text
pyproject.toml
src/amxfl/
  __init__.py                  # public exports: BaseAgent, contracts, state, AMXFL (M2 facade)
  core/
    __init__.py
    errors.py                  # AMXFLError hierarchy + FailureCode enum
    contracts.py               # EvidenceItem, AgentRequest/Response, ids/StrictModel
    state.py                   # SessionState, LearnerState, GroupState, Provenance, StateValue
    context.py                 # AgentContext, TurnRequest, TurnResult
    agent.py                   # BaseAgent ABC, AgentConfig, capabilities, validate_output
    registry.py                # AgentRegistry
    events.py                  # Event, EventType, EventBus
    store.py                   # SessionStore protocol + InMemorySessionStore (M1/M2)
  providers/
    __init__.py
    base.py                    # ModelProvider ABC, ChatMessage, CompletionRequest/Response, errors
    fake.py                    # FakeProvider for deterministic tests
    openai_compatible.py       # configurable HTTP provider (Groq/OpenAI-compatible), no hardcoded provider
  orchestration/
    __init__.py
    engine.py                  # OrchestrationEngine owns deterministic lifecycle
    recovery.py                # retry/timeout/repair/fallback policy and executor
    execution.py               # bounded agent invocation helper (timeouts, tracing)
  policies/
    __init__.py
    engine.py                  # PolicyEngine
    rules.py                   # deterministic PolicyRule protocol + concrete rules
    interventions.py           # InterventionDefinition, InterventionRegistry, catalog loaders
    catalog/rar_v1.yaml        # versioned RAR taxonomy v1 (no silent edits)
  validation/
    __init__.py
    validator.py               # CompositeResponseValidator + check registry
    checks.py                  # deterministic checks: leakage, grounding, target, constraints, intent
    models.py                  # ResponseValidationRequest/Report, CheckResult
  observability/
    __init__.py
    tracing.py                 # DecisionTrace, TraceStep, TraceSink, JsonlTraceSink
  evaluation/
    metrics/equity.py          # versioned equity metric (M3/M4 may extend; fix later under v2)
```

**M1 scope:** `core/*`, `providers/*`, `pyproject.toml`, tests, docs skeleton.  
**M2 scope:** `orchestration/*`, `policies/*`, `validation/*`, `observability/tracing.py`, integration tests.  
**Explicitly deferred:** concrete specialized agents and retrieval implementations (M3), benchmark/experiment reruns and metric v2 rollout (M4), WebXR reconnection (M5). Do not add adaptive intelligence or new production agents in M1/M2.

### 3.2 `pyproject.toml` (M1)

```toml
[build-system]
requires = ["setuptools>=69", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "amxfl"
version = "0.1.0"
description = "AMX-FL: policy-governed agentic pedagogical orchestration framework"
requires-python = ">=3.11"
dependencies = [
  "pydantic>=2.7,<3",
]

[project.optional-dependencies]
http = ["httpx>=0.27,<1"]
yaml = ["pyyaml>=6,<7"]
dev = ["pytest>=8", "pytest-asyncio>=0.23", "ruff>=0.6", "mypy>=1.10"]

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

- No provider SDK or WebXR dependency in core. API keys are read from environment/config at adapter initialization; never serialized or logged.

### 3.3 M1 schemas and interfaces

All public models use Pydantic v2 with `extra="forbid"`, explicit `schema_version` on persisted/contract models, UTC timestamps, and immutable/frozen models where passed across boundaries (state updates replace snapshots via store). Example schema definitions:

```python
# core/contracts.py
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

class Provenance(StrictModel):
    kind: Literal["observed", "inferred", "system"]
    source: str
    method: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    at: datetime = Field(default_factory=utcnow)

T = TypeVar("T")

class StateValue(StrictModel, Generic[T]):
    value: T
    provenance: Provenance

class EvidenceItem(StrictModel):
    evidence_id: str
    content: str
    source_id: str
    source_type: str
    relevance_score: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    retrieved_at: datetime = Field(default_factory=utcnow)

class InteractionTurn(StrictModel):
    turn_id: str = Field(default_factory=lambda: new_id("turn"))
    speaker_id: str
    role: Literal["learner", "tutor", "moderator", "system"]
    text: str
    at: datetime = Field(default_factory=utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

class SessionState(StrictModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    session_id: str
    environment: str
    learning_objective: str
    activity: str
    current_question: str | None = None
    participant_ids: tuple[str, ...] = ()
    interaction_history: tuple[InteractionTurn, ...] = ()
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

class LearnerState(StrictModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    learner_id: str
    session_id: str
    observed_uncertainty: tuple[StateValue[str], ...] = ()
    observed_misconceptions: tuple[StateValue[str], ...] = ()
    inferred_understanding: tuple[StateValue[float], ...] = ()
    assistance_history: tuple[InteractionTurn, ...] = ()
    observed_response_count: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utcnow)

class GroupState(StrictModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    group_id: str
    session_id: str
    participant_ids: tuple[str, ...] = ()
    participation_distribution: tuple[StateValue[dict[str, float]], ...] = ()
    unresolved_disagreements: tuple[StateValue[str], ...] = ()
    shared_conclusions: tuple[StateValue[str], ...] = ()
    collaborative_progress: tuple[StateValue[float], ...] = ()
    updated_at: datetime = Field(default_factory=utcnow)

class AgentCapabilities(StrictModel):
    roles: tuple[str, ...]
    input_models: tuple[str, ...]
    output_models: tuple[str, ...]
    requires_provider: bool = False

class AgentConfig(StrictModel):
    agent_id: str
    version: str
    timeout_s: float = Field(default=30.0, gt=0.0, le=600.0)
    max_retries: int = Field(default=0, ge=0, le=5)
    parameters: dict[str, Any] = Field(default_factory=dict)

class AgentRequest(StrictModel):
    request_id: str = Field(default_factory=lambda: new_id("req"))
    session_id: str
    turn_id: str
    task: str
    payload: dict[str, Any] = Field(default_factory=dict)
    trace_id: str
    created_at: datetime = Field(default_factory=utcnow)

class TokenUsage(StrictModel):
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)

class AgentError(StrictModel):
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)

class AgentResponse(StrictModel):
    request_id: str
    agent_id: str
    agent_version: str
    status: Literal["ok", "error"]
    output: dict[str, Any] = Field(default_factory=dict)
    error: AgentError | None = None
    latency_ms: float = Field(ge=0.0)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    provider: str | None = None
    model: str | None = None
    trace_id: str

class AgentContext(StrictModel):
    trace_id: str
    session: SessionState
    learners: dict[str, LearnerState] = Field(default_factory=dict)
    group: GroupState | None = None
    evidence: tuple[EvidenceItem, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)
```

```python
# core/agent.py
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, ClassVar
from pydantic import BaseModel, ValidationError

class ValidationResult(StrictModel):
    valid: bool
    errors: tuple[str, ...] = ()

class BaseAgent(ABC):
    agent_id: ClassVar[str]
    version: ClassVar[str]
    capabilities: ClassVar[AgentCapabilities]
    output_model: ClassVar[type[BaseModel]]

    def __init__(self, config: AgentConfig, provider: ModelProvider | None = None) -> None:
        self.config = config
        self.provider = provider

    @abstractmethod
    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        """Execute one bounded task and return the envelope; never own orchestration."""

    def validate_output(self, output: Mapping[str, Any]) -> ValidationResult:
        try:
            self.output_model.model_validate(dict(output))
            return ValidationResult(valid=True)
        except ValidationError as exc:
            return ValidationResult(valid=False, errors=(str(exc),))
```

**Event bus (`core/events.py`):** `Event` has `event_id`, `type` (`SESSION_CREATED`, `TURN_RECEIVED`, `AGENT_INVOKED`, `AGENT_COMPLETED`, `AGENT_FAILED`, `POLICY_EVALUATED`, `INTERVENTION_SELECTED`, `RESPONSE_VALIDATED`, `RESPONSE_REJECTED`, `RECOVERY_APPLIED`, `INTERVENTION_DELIVERED`, `STATE_UPDATED`), `session_id`, `trace_id`, `source`, `payload`, `occurred_at`. `EventBus.subscribe(event_type, handler)` and `async publish(event) -> EventPublishReport`; handlers run in deterministic registration order, failures are collected into `report.failures` and never silently discarded (orchestration records them in trace/sink).

**Registry (`core/registry.py`):** `AgentRegistry.register(agent)` rejects duplicate `agent_id` with `DuplicateAgentError`; `get(agent_id)`, `list_descriptors()`, and `find_by_role(role) -> tuple[BaseAgent, ...]` resolve from declared capabilities. No core imports of concrete agents.

**Provider abstraction (`providers/base.py`):**

```python
class ChatMessage(StrictModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str

class CompletionRequest(StrictModel):
    request_id: str = Field(default_factory=lambda: new_id("cmp"))
    model: str
    messages: tuple[ChatMessage, ...]
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_s: float = Field(default=30.0, gt=0.0)
    metadata: dict[str, str] = Field(default_factory=dict)

class CompletionResponse(StrictModel):
    request_id: str
    provider: str
    model: str
    content: str
    finish_reason: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)
    latency_ms: float = Field(ge=0.0)

class ModelProvider(ABC):
    name: ClassVar[str]

    @abstractmethod
    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        ...
```

Provider errors use `ProviderError(code, message, retryable, status_code=None)` with subclasses for timeout, rate-limit, auth, malformed response. `FakeProvider` supports scripted outputs/errors and request capture. `OpenAICompatibleProvider` takes `base_url`, `api_key_env`, `model`, `timeout_s`, retry settings; never embeds keys or provider-specific logic in core.

### 3.4 M2 schemas and interfaces

**Versioned intervention taxonomy (`policies/interventions.py`, `catalog/rar_v1.yaml`):**

```python
class ValidationCriterion(StrictModel):
    check_id: str
    required: bool = True
    params: dict[str, Any] = Field(default_factory=dict)

class InterventionDefinition(StrictModel):
    intervention_id: str          # e.g. "rar.reflective_questioning"
    version: str                  # e.g. "1.0.0"
    name: str
    purpose: str
    trigger_conditions: tuple[str, ...]
    preconditions: tuple[str, ...]
    intended_outcome: str
    applicable_policy_ids: tuple[str, ...]
    target_agent_role: str
    validation_criteria: tuple[ValidationCriterion, ...]
    fallback_intervention_id: str | None = None
```

The v1 catalog defines the eight named interventions from the proposal (`reflective_questioning`, `conceptual_hint`, `guided_explanation`, `misconception_correction`, `evidence_request`, `peer_engagement`, `conflict_mediation`, `consolidation`). Loader validates Pydantic schema, unique `(intervention_id, version)`, resolvable fallback IDs, acyclic fallback chains, and known `check_id`s. A catalog bundle carries `taxonomy_version` and `config_hash`; any edit creates a new version/snapshot (legacy v1 remains reproducible).

```yaml
# policies/catalog/rar_v1.yaml (excerpt)
schema_version: "1.0.0"
taxonomy_id: "rar"
entries:
  - intervention_id: "rar.reflective_questioning"
    version: "1.0.0"
    name: "Reflective questioning"
    purpose: "Stimulate learner reasoning without supplying the answer."
    trigger_conditions: ["learner_requests_direct_answer", "uncertain_reasoning"]
    preconditions: ["session.learning_objective is not null"]
    intended_outcome: "Learner articulates a next reasoning step."
    applicable_policy_ids: ["no_answer_leakage", "role_and_length"]
    target_agent_role: "tutor"
    validation_criteria:
      - {check_id: "intended_intervention", required: true}
      - {check_id: "answer_leakage", required: true}
      - {check_id: "constraints", required: true}
    fallback_intervention_id: "rar.conceptual_hint"
```

**Moderator assessment contract (M2 engine input; concrete RARModerator arrives M3):**

```python
class SituationAssessment(StrictModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    intervention_required: bool
    situation: str
    recommended_intervention_id: str | None = None
    policy_reference: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)  # illustrative, not calibrated
    reasoning_summary: str
    target_learner_id: str | None = None
```

**Policy engine (`policies/engine.py`, `rules.py`):** deterministic Python; no LLM call in `PolicyEngine`. `PolicyRule` exposes `rule_id`, `version`, sync `evaluate(PolicyContext) -> RuleOutcome`. `PolicyContext` holds immutable session/learner/group snapshot, `SituationAssessment`, candidate `InterventionDefinition`, evidence, answer keys, constraints. `PolicyDecision` contains `decision` (`allow`/`deny`/`no_intervention`), `policy_version`, selected intervention ID/version, outcomes, constraints, and is recorded in trace. Initial rules: no-answer-leakage requirement, allowed-intervention whitelist/role binding, precondition checks, required-evidence check, length/format constraints, explicit no-intervention when assessment says not required. Denials select a catalog fallback where policy permits, otherwise return `no_intervention`/failure explicitly.

**Response validation (`validation/`):**

```python
CheckStatus = Literal["passed", "failed", "not_applicable", "error"]

class CheckResult(StrictModel):
    check_id: str
    check_version: str
    status: CheckStatus
    severity: Literal["info", "warning", "blocking"] = "blocking"
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)

class ResponseValidationRequest(StrictModel):
    trace_id: str
    session_id: str
    intervention: InterventionDefinition
    assessment: SituationAssessment
    draft_text: str
    context: AgentContext
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    attempt: int = Field(default=1, ge=1)

class ResponseValidationReport(StrictModel):
    report_id: str = Field(default_factory=lambda: new_id("val"))
    valid: bool
    verdict: Literal["pass", "retry", "fallback", "block"]
    checks: tuple[CheckResult, ...]
    validator_version: str = "1.0.0"

class ResponseCheck(ABC):
    check_id: ClassVar[str]
    check_version: ClassVar[str]
    @abstractmethod
    async def run(self, request: ResponseValidationRequest) -> CheckResult:
        ...
```

M2 implements deterministic checks:
- **`answer_leakage`**: normalized/canonical comparison against `answer_keys`/reference-derived answer spans, numeric/expression extraction, and final-answer patterns; flags blocking failure on match. Explicitly bounds what deterministic matching can prove; semantic checks may be model-assisted later with structured schema and fail-closed behavior.
- **`intended_intervention`**: verifies response satisfies the selected intervention's required purpose/next-step criteria from catalog; can be rule-based in M2 and model-assisted in M3 with schema validation.
- **`misconception_targeting`**: requires referenced misconception target/evidence when the intervention is misconception correction; checks response references the identified target rather than a generic hint.
- **`evidence_grounding`**: every cited evidence ID must exist in `context.evidence`; when grounding required, checks quoted/claimed evidence against supplied content and flags unsupported assertions.
- **`constraints`**: length/format/role/safety constraints from session policy and catalog.

`CompositeResponseValidator.validate()` runs configured checks, aggregates blocking failures, and fails closed: a check `error` is never treated as `passed`. Only `valid=True` reports can lead to delivery.

**Failure recovery (`orchestration/recovery.py`):** typed `FailureCode` (`provider_timeout`, `provider_rate_limited`, `provider_auth_failed`, `provider_malformed`, `agent_timeout`, `agent_schema_invalid`, `agent_error`, `policy_denied`, `response_validation_failed`, `deadline_exceeded`); `RecoveryPolicy.plan(failure, attempt, intervention, config) -> RecoveryDecision(action=retry|repair|fallback|abort, delay_ms, next_intervention_id)`. Rules: retry only retryable provider/transient errors up to bounded attempts with bounded exponential backoff/jitter; schema failure may trigger one explicit repair attempt against validated schema; validation failure triggers retry/repair or policy-approved fallback intervention; every fallback passes policy + validator; exhausted recovery returns explicit `held`/`failed` outcome with no response delivered—never a canned response marked `"Validated"`. All attempts/steps traced.

**Decision tracing (`observability/tracing.py`):**

```python
class TraceStep(StrictModel):
    step_id: str = Field(default_factory=lambda: new_id("step"))
    name: str
    kind: Literal["state", "agent", "policy", "validation", "recovery", "delivery"]
    status: Literal["ok", "failed", "skipped"]
    started_at: datetime
    ended_at: datetime | None = None
    attempt: int = Field(default=1, ge=1)
    agent_id: str | None = None
    agent_version: str | None = None
    provider: str | None = None
    model: str | None = None
    input_hash: str | None = None      # SHA-256 canonical JSON; no raw learner text by default
    output_hash: str | None = None
    error_code: str | None = None
    usage: TokenUsage | None = None

class DecisionTrace(StrictModel):
    trace_id: str
    session_id: str
    turn_id: str
    engine_version: str
    policy_version: str
    taxonomy_version: str
    config_hash: str
    steps: tuple[TraceStep, ...] = ()
    selected_intervention_id: str | None = None
    validation_report_id: str | None = None
    outcome_status: Literal["completed", "no_intervention", "held", "failed"] | None = None
    created_at: datetime = Field(default_factory=utcnow)
```

`TraceSink` protocol (`write(trace)`); `InMemoryTraceSink` for tests and `JsonlTraceSink` for runtime with explicit retention/redaction config. Trace reconstructs the full path from request through assessment, policy, generation, validation, recovery, and delivery.

**Orchestration engine (`orchestration/engine.py` / `AMXFL` facade):**

```python
class TurnRequest(StrictModel):
    session_id: str
    learner_id: str
    message: str = Field(min_length=1, max_length=4000)
    metadata: dict[str, Any] = Field(default_factory=dict)

class TurnResult(StrictModel):
    turn_id: str
    trace_id: str
    status: Literal["delivered", "no_intervention", "held", "failed"]
    intervention_id: str | None = None
    response_text: str | None = None
    validation_report_id: str | None = None
    failure: AgentError | None = None
```

Engine workflow (deterministic Python owns transitions):
1. Validate `TurnRequest`; load session/learner/group snapshot; append observed turn via store; emit `TURN_RECEIVED`.
2. Resolve role agent via registry; invoke with timeout/retry/trace; validate structured output against expected Pydantic model (e.g. `SituationAssessment`); malformed output triggers recovery.
3. Call `PolicyEngine` with snapshot/assessment/evidence; select/deny intervention deterministically; record `PolicyDecision`.
4. Resolve target agent role; generate bounded candidate response; validate via `CompositeResponseValidator`; on failure recover via retry/repair/fallback and revalidate; deliver only valid response.
5. Update state only through typed store/state-update rules (M3 extends adaptive updates); emit events; persist `DecisionTrace`; return `TurnResult`.

Agents never call other agents, mutate state directly, or write final traces/kernel decisions. Engine handles agent/provider errors explicitly; no silent defaults.

### 3.5 Test plan

**M1 tests (`tests/unit`, `tests/contract`):**
- **Schemas/state:** reject extra fields, invalid timestamps, invalid confidence bounds; round-trip JSON; observed vs inferred `StateValue` provenance preserved; session/learner/group separation; immutable snapshot cannot be mutated by agents.
- **BaseAgent/registry:** implement a dummy agent outside core, register, resolve by role, execute via fake context without changing core; duplicate ID rejected; unknown role/agent raises explicit error; `BaseAgent.validate_output` rejects missing/wrong-type fields.
- **EventBus:** subscriber ordering; multiple subscribers; handler exception appears in `EventPublishReport.failures` and does not disappear; event payload schema; async handlers awaited.
- **Provider abstraction:** `FakeProvider` records requests/returns scripted output; provider error classification (`retryable` flags); `OpenAICompatibleProvider` tested with mocked transport: auth header present but never logged, timeout/rate-limit maps to typed errors, no network calls in CI; switching provider requires config only.
- **No secrets/config:** env key not serialized in models/logs; provider config validation fails fast on missing key only at call/initialization per policy, with explicit error.
- **Exit criterion test:** new agent registered and executed through registry without modifying `amxfl.core`.

**M2 tests (`tests/unit`, `tests/integration`, `tests/regression`):**
- **Catalog/interventions:** Pydantic validation; unique IDs/versions; fallback cycles rejected; unknown check IDs rejected; golden hash/snapshot for `rar_v1`; loading changed catalog requires new version and records `taxonomy_version`/`config_hash`.
- **Policy engine:** each rule allow/deny; deterministic priority/no LLM; no-intervention path; denials include outcomes; policy version/config recorded; policy context cannot be mutated.
- **Response validator:** fixture matrix—valid response passes; answer leakage exact/numeric/paraphrase-case caught where deterministic; wrong intervention rejected; misconception mismatch rejected; missing/invalid evidence ID rejected; unsupported grounded claim rejected; constraint violations rejected; check exceptions produce `error` → not valid/recovery; validator never treats not-applicable check as pass when required.
- **Orchestration integration (scripted FakeProvider + dummy agents):** happy path end-to-end with ordered trace steps/events and state update; policy denial → fallback validated or explicit no intervention; agent timeout → retry bounded; provider rate limit retryable vs auth non-retryable abort; malformed agent JSON/schema → repair/retry/fallback, never enters policy/control; responder validation failure → retry/fallback; fallback invalid/exhausted → `held`/`failed` with no delivered text; missing agent role explicit failure.
- **Recovery:** attempt cap respected; backoff bounds; deterministic with injected clock/seed; every failure has trace/error code; no silent canned response labeled validated.
- **Tracing/observability:** `DecisionTrace` reconstructs complete intervention path; canonical input/output hashes; redaction/retention config; `JsonlTraceSink` append/read round trip; no raw learner text by default; no API keys/tokens in traces/logs.
- **Concurrency/isolation:** two sessions processed concurrently have isolated state/traces and no cross-session event leakage; store serializes updates.
- **Reproducibility/regression:** golden trace for a fixed scripted scenario (IDs/timestamps injected/monkeypatched) matches byte-for-byte except allowed fields; v1 benchmark data/results untouched (checksum test); package tests run fully offline.
- **Exit criterion test:** complete intervention through engine yields traceable policy decisions, validated response, and controlled failure behavior.

### 3.6 Required decisions before implementation edits

1. **Baseline preservation:** initialize git with a baseline commit/tag (e.g., `baseline/rar-1.0`) or create a SHA-256 immutable archive before any source edit?
2. **Legacy placement:** freeze existing scripts/data/results under `benchmarks/v1/` + `legacy/` while building the framework package, or keep originals in place and add versioned copies? (Recommended: immutable snapshot + versioned new paths.)
3. **Metric v2 rollout timing:** treat equity/statistics fixes as M4 versioned evaluation work (recommended so M1/M2 stay framework-only) or immediately patch legacy scripts?
