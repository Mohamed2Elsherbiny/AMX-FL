# AMX-FL / RAR: Designing an Agentic Moderator for Immersive Flipped Learning

Reproducibility repository for the manuscript:

> **Designing an Agentic Moderator for Immersive Flipped Learning: The
> Retrieve-Augmented Reflection (RAR) Architecture.**
> Mohamed Ibrahim Abdelaziz, Independent Researcher.
> Working paper; the earlier journal submission attempt was canceled and a
> target venue for a revised manuscript is to be determined.

This repository contains the manuscript source and PDF, the frozen v1 evaluation
evidence, legacy reference code, the deterministic versioned v2 and v3
evaluation/statistics outputs, P5 offline experiment inputs, and the AMX-FL
framework (`src/amxfl/`, package version 3.0.0).

**Author:** Mohamed Ibrahim Abdelaziz (Independent Researcher) —
ORCID [0009-0008-9652-2159](https://orcid.org/0009-0008-9652-2159).
Public citation metadata is in `CITATION.cff` and `codemeta.json`; Zenodo
release metadata is in `.zenodo.json`. The public
source repository is [GitHub](https://github.com/Mohamed2Elsherbiny/AMX-FL).
A Zenodo archive DOI will be minted for the reviewed release when it is
published; earlier version-specific DOIs are not reused for this revision, so
no DOI is asserted here yet.

## Citation

> Abdelaziz, M. I. (2026). *Designing an Agentic Moderator for Immersive
> Flipped Learning: The Retrieve-Augmented Reflection (RAR) Architecture*
> (v3.1.0). Working paper. https://github.com/Mohamed2Elsherbiny/AMX-FL

Cite the repository until the reviewed release receives its Zenodo DOI; replace
this citation with the minted version DOI once it is published.

---

## Repository layout

```text
├── README.md                  # this file
├── LICENSE                    # MIT (software) / CC-BY-4.0 (paper, data, artifacts)
├── CITATION.cff               # machine-readable citation metadata
├── codemeta.json              # CodeMeta software metadata
├── .zenodo.json               # Zenodo GitHub-release metadata
├── DATA_PROVENANCE.md         # dataset/model provenance and third-party attribution
├── pyproject.toml             # AMX-FL 3.0 package metadata
│
├── src/amxfl/                 # AMX-FL framework (M1–M5; 3.0 P1–P5 additions)
│   ├── core/                  # contracts, state, events, registry, store
│   ├── providers/             # provider abstraction + OpenAI-compatible HTTP provider
│   ├── policies/              # policy engines, layered policies, RAR intervention catalog
│   ├── validation/            # fail-closed response validation
│   ├── orchestration/         # deterministic orchestration, recovery, tracing hooks
│   ├── knowledge/             # retrieval contracts, sources, strategies, evaluation
│   ├── agents/                # RARModerator, LearningTutor, EquityMonitor, Evaluator
│   ├── observability/         # decision traces and trace sinks
│   ├── evaluation/            # M4 deterministic statistics, v2 pipeline, v3 re-judge supplement
│   ├── governance/            # M5 auth, consent, retention, redaction, audit
│   ├── integration/           # WebXR gateway and v3 environment adapters
│   ├── coordination/          # 3.0 capability contracts, discovery, protocols, traces
│   ├── runtime/               # 3.0 lifecycle, supervisor, journal, checkpoints, replay
│   ├── state/                 # 3.0 scoped state manager, views, in-memory adapters
│   ├── context/               # 3.0 domain-neutral knowledge service
│   ├── domains/rar/           # 3.0 RAR capability contracts, agents, workflow
│   └── experiments/           # 3.0 P5 deterministic E0–E4 and ablation harness
├── tests/                     # unit, contract, integration, v3, baseline-integrity tests
├── docs/
│   ├── m0/                    # repository audit, migration matrix, baseline record
│   ├── m1_m2/                 # framework core and orchestration implementation record
│   ├── m3/                    # knowledge services and specialized agents record
│   ├── m4/                    # versioned evaluation/statistics v2 and v3 record
│   ├── m5/                    # WebXR gateway, governance, release reconciliation
│   └── v3/                    # AMX-FL 3.0 design, ADRs, and P1–P5 records
│
├── benchmarks/v1/             # FROZEN v1 datasets, responses, results, artifacts
├── benchmarks/v2/             # deterministic corrected versioned analyses (M4, preserved)
├── benchmarks/v3/             # deterministic v3 analyses with re-judged missing labels
├── benchmarks/p5/             # P5 offline recorded-fixture inputs
├── legacy/                    # original scripts, VR chatroom PoC, requirements (manifested)
└── paper/                     # LaTeX manuscript source and compiled PDF
```

`benchmarks/v1/` and `legacy/` are SHA-256-manifested historical snapshots.
Preserve the frozen benchmark evidence in place. The publication copy records
one explicit, versioned maintenance change in
`legacy/vr_chatroom/static/index.html` (removal of a placeholder URL) with an
updated `legacy/SHA256SUMS`; see `legacy/README.md`. See `docs/m0/BASELINE.md`
for the baseline archive checksum and freeze decisions.

---

## AMX-FL framework

The framework separates deterministic control from agent intelligence:
deterministic Python owns orchestration, policy evaluation, response validation,
recovery, state transitions, and tracing; agents return schema-validated
structured outputs through a provider-neutral interface. The LLM output is
always validated before it can influence control flow or downstream use.

Implemented milestones: M0 baseline preservation, M1 framework core, M2
orchestration/policy governance, M3 intelligence/knowledge services, M4
versioned evaluation/statistics v2/v3, and M5 WebXR gateway, learner-data
governance, and release reconciliation. Governance and retrieval/optional agents
are opt-in; the default `AMXFL()` flow remains deterministic and provider-neutral.

### Install and test

```bash
python -m pip install -e ".[dev]"
pytest
```

Core dependencies are Pydantic v2 and PyYAML. Install the `http` extra
(`python -m pip install -e ".[http]"`) to use the configurable
`OpenAICompatibleProvider`. Provider base URL, model, and API-key environment
variable name are configuration values; no secrets are stored in code, models,
traces, or logs. Live API runs remain optional and are not required to
regenerate the deterministic v2 analyses from frozen v1 records.

### Minimal usage sketch

```python
from amxfl import AMXFL, AgentRegistry

# Register project-specific agents implementing BaseAgent for moderator/tutor
# (or use RARModerator / LearningTutor with a configured ModelProvider).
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

### Optional learner-data governance and WebXR gateway

`LearnerDataGovernor` provides fail-closed bearer-token authentication (only
SHA-256 token digests are retained; plaintext tokens are never stored, logged,
or returned), explicit learner consent with scopes/expiry/revocation,
sensitive-metadata redaction, retention purging, learner data export/erasure,
and content-minimized audit records. `WebXRGateway` is a transport-agnostic
typed adapter that maps WebXR join/chat/leave/ping messages onto governed
AMXFL sessions; host applications forward decoded messages into
`gateway.handle(connection_id, message)` and send the returned outbound payload
back to the client.

```python
import os
from amxfl import (
    AMXFL,
    DataGovernancePolicy,
    LearnerDataGovernor,
    Principal,
    TokenAuthenticator,
    WebXRGateway,
)

governor = LearnerDataGovernor(
    DataGovernancePolicy(),
    authenticator=TokenAuthenticator.from_tokens(
        {os.environ["AMXFL_LEARNER_TOKEN"]: Principal(principal_id="student_01")}
    ),
)
framework = AMXFL(registry=registry, governor=governor)
session = await framework.create_session(
    learning_objective="Solve 2x + 3 = 11",
    environment="immersive_vr",
    participant_ids=("student_01", "student_02"),
    session_id="demo-session",
)
consent = await governor.grant_consent(
    learner_id="student_01", session_id="demo-session"
)
result = await session.process(
    learner_id="student_01",
    message="Can you explain the first step?",
    answer_keys=("4",),
    principal=Principal(principal_id="student_01"),
    consent_id=consent.consent_id,
)
gateway = WebXRGateway(framework)
outbound = await gateway.handle(
    "connection-1",
    {
        "type": "join",
        "session_id": "demo-session",
        "learner_id": "student_01",
        "token": os.environ["AMXFL_LEARNER_TOKEN"],
        "consent_id": consent.consent_id,
    },
)
```

The default store is in-memory for local demos/tests. Production deployments
must supply durable storage and a secret manager, and human-subject research
must use an approved consent/IRB data-management process. See
`docs/m1_m2/IMPLEMENTATION.md`, `docs/m3/IMPLEMENTATION.md`,
`docs/m4/IMPLEMENTATION.md`, and `docs/m5/IMPLEMENTATION.md`.

---

## Versioned evaluation/statistics v3 (re-judged missing labels)

v3 preserves frozen `benchmarks/v1/` and `benchmarks/v2/` unchanged and writes a
new deterministic tree under `benchmarks/v3/`. It fills only the 24 originally
missing baseline judge cells (source records 24 and 41) from a validated, saved
Groq re-judge capture using the legacy MRBench judge prompt semantics, then
recomputes statistics, IRR, sensitivity analyses, and artifacts 14–17.

```bash
PYTHONPATH=src python -m amxfl.evaluation --version 3
(cd benchmarks/v3 && sha256sum -c SHA256SUMS)
```

The live capture is a preserved input at
`benchmarks/v3/rejudge/raw_judge_responses_v3.json` (3 model calls filling 24
cells); regeneration validates it and makes no network calls. No API key or
authorization header is stored. Capture provenance, request/response hashes,
and limitations are recorded in `benchmarks/v3/rejudge/PROVENANCE.md`.

### v3 results (from `benchmarks/v3/results/stats_summary_v3.json`)

Primary analysis: **n=42 records** from **41 unique MathDial problem IDs**
(42 canonical instance IDs). Mean DAMR baseline **79.89%** → RAR **96.65%**.

| Dimension (v3) | n paired | Baseline DAMR % [95% Wilson CI] | RAR DAMR % [95% Wilson CI] | b/c | McNemar p |
|---|---:|---:|---:|---:|---:|
| Mistake identification | 41 | 78.05 [63.29, 88.00] | 85.37 [71.56, 93.12] | 0/3 | 0.250 |
| Mistake location | 41 | 78.05 [63.29, 88.00] | 87.80 [74.46, 94.68] | 0/4 | 0.125 |
| Not revealing answer | 42 | 9.52 [3.77, 22.07] | 100.00 [91.62, 100.00] | 0/38 | <0.001 |
| Providing guidance | 41 | 87.80 [74.46, 94.68] | 100.00 [91.43, 100.00] | 0/5 | 0.062 |
| Actionability | 42 | 88.10 [75.00, 94.81] | 100.00 [91.62, 100.00] | 0/5 | 0.062 |
| Coherence | 42 | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |
| Encouraging tone | 42 | 100.00 [91.62, 100.00] | 100.00 [91.62, 100.00] | 0/0 | 1.000 |
| Human-likeness | 42 | 100.00 [91.62, 100.00] | 100.00 [91.62, 100.00] | 0/0 | 1.000 |

- **Missing labels:** 0 of 2,016 judge cells remain missing after the v3
  re-judge (previously 24 in v2). Consensus status counts: majority 669, tie 3
  (the remaining ties are pre-existing three-way label disagreements and are
  excluded per dimension).
- **IRR (missing cells excluded pairwise):** mean pairwise Cohen's κ =
  **0.623**; Krippendorff's α (nominal) = **0.9044** (672 units used, 0 skipped).
  The re-judge changed baseline labels at source records 24 and 41, so v3 IRR is
  not expected to equal v2 IRR.
- **Sensitivity:** complete-case records n=42 give the same mean DAMR 79.89% →
  96.65% (κ 0.623, α 0.9044); excluding the repeated problem `qid 6000063` (n=41)
  gives 80.02% → 97.19%.
- **Re-judge parameters and limitations:** legacy prompt, endpoint
  `https://api.groq.com/openai/v1/chat/completions`, models
  `openai/gpt-oss-20b` and `openai/gpt-oss-120b`, temperature 0.0 were used;
  because legacy `max_tokens=1200` truncated current reasoning-model output, the
  capture used `max_tokens=4096` and `seed=0`. Hosted reasoning models are not
  strictly deterministic, so v3 conditions on the single saved capture; live
  re-capture can change labels and is not part of deterministic regeneration.
- **Latency and synthetic equity:** label-independent and unchanged in substance;
  v3 recomputes them from frozen v1 inputs with v3 versioning. Primary latency
  still uses all 42 records; the legacy ≤3000 ms subset (n=5) remains sensitivity
  only; cost remains `not_available_in_v1_records`. The synthetic equity
  stress-test remains a stipulated mechanism simulation, not human-subject
  evidence.

v3 reports are at `benchmarks/v3/artifacts/14-benchmark-results-v3.md` through
`17-latency-v3.md`, with `MANIFEST.json` and `SHA256SUMS`.

---

## Versioned evaluation/statistics v2 (M4, preserved)

v3 supersedes v2 for reporting; `benchmarks/v2/` remains frozen and reproducible.

M4 keeps `benchmarks/v1/` frozen and writes corrected deterministic outputs under
`benchmarks/v2/`:

```bash
PYTHONPATH=src python -m amxfl.evaluation
(cd benchmarks/v2 && sha256sum -c SHA256SUMS)
```

The pipeline recomputes inter-rater reliability and benchmark statistics with
missing judge labels treated as missing (`None`), never as an empty-string
category. Consensus uses available non-missing judges; ties (`None`) and
single-judge cells are explicitly flagged and disclosed. It reports complete-case
and repeated-problem sensitivity analyses, normalizes canonical instance IDs
(disclosing the duplicate problem `qid 6000063` at source indices 33–34), and
writes all-record primary latency statistics with the legacy 3000 ms subset
reported only as a disclosed sensitivity analysis. The v2 synthetic equity
stress-test uses `equity_token_metric@2.0.0`, retains zero-token roster
participants in the denominator, excludes tutor turns, and labels the stimulated
reply as stipulated rather than observed human behavior.

### Corrected v2 results (from `benchmarks/v2/results/stats_summary_v2.json`)

Primary analysis: **n=42 records** from **41 unique MathDial problem IDs**
(42 canonical instance IDs). Mean DAMR baseline **78.99%** → RAR **96.65%**.

| Dimension (v2) | n paired | Baseline DAMR % [95% Wilson CI] | RAR DAMR % [95% Wilson CI] | b/c | McNemar p |
|---|---:|---:|---:|---:|---:|
| Mistake identification | 41 | 78.05 [63.29, 88.00] | 85.37 [71.56, 93.12] | 0/3 | 0.250 |
| Mistake location | 41 | 78.05 [63.29, 88.00] | 87.80 [74.46, 94.68] | 0/4 | 0.125 |
| Not revealing answer | 42 | 9.52 [3.77, 22.07] | 100.00 [91.62, 100.00] | 0/38 | <0.001 |
| Providing guidance | 41 | 85.37 [71.56, 93.12] | 100.00 [91.43, 100.00] | 0/6 | 0.031 |
| Actionability | 42 | 85.71 [72.16, 93.28] | 100.00 [91.62, 100.00] | 0/6 | 0.031 |
| Coherence | 42 | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |
| Encouraging tone | 41 | 100.00 [91.43, 100.00] | 100.00 [91.43, 100.00] | 0/0 | 1.000 |
| Human-likeness | 42 | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |

- **IRR (available labels only):** mean pairwise Cohen's κ = **0.6261**
  (gpt-oss-20b vs gpt-oss-120b 0.8898; qwen3.8-27b vs gpt-oss-120b 0.4833;
  qwen3.8-27b vs gpt-oss-20b 0.5052); Krippendorff's α (nominal) = **0.9204**
  (664 units used, 8 skipped).
- **Missing judge labels:** 24 of 2,016 judge cells (1.19%) are missing, all in
  baseline responses at source indices 24 (gpt-oss-20b, 8 cells) and 41
  (gpt-oss-120b and gpt-oss-20b, 16 cells). Consensus status counts: majority
  660, single_judge 8, tie 4; ties/zero-label cells are excluded per dimension.
- **Sensitivity:** complete-case records n=40 give mean DAMR 80.46% → 96.47%
  (κ 0.6256, α 0.9205); excluding the repeated problem `qid 6000063` n=41 gives
  mean DAMR 79.10% → 97.19%.
- **Latency (primary, all 42 records, no post-hoc exclusion):** total mean
  24,179.5 ms, median 14,473.0 ms, SD 68,914.4 ms, range 3,550.4–464,606.2 ms,
  P90 18,539.2 ms. The legacy ≤3000 ms subset retains n=5 records (total mean
  3,970.1 ms) and is reported only as a disclosed sensitivity analysis. Cost is
  `not_available_in_v1_records` and is not estimated.
- **Synthetic equity stress-test (`benchmarks/v2/results/equity_stress_summary_v2.json`):**
  50 synthetic groups, all triggered intervention; H_norm mean 0.6083 (SD 0.1340)
  → 0.7423 (SD 0.1254), mean delta +0.1341, 50/50 improved. This is a mechanism
  simulation with stipulated invited replies, not human-subject evidence.

Reports are regenerated at `benchmarks/v2/artifacts/14-benchmark-results-v2.md`
through `17-latency-v2.md`, with `MANIFEST.json` and `SHA256SUMS`.

### Historical v1 results (preserved, not rewritten)

`benchmarks/v1/` retains the original frozen outputs. Its authoritative
`stats_summary.json` reported n=42 records / 41 unique `qid` with mean baseline
DAMR 78.0% → RAR 96.1%, not-revealing 9.5% → 100% (p<0.001), guidance 83.3% →
100% (p=0.016), actionability 85.7% → 100% (p=0.031), mean κ 0.603, and α 0.920.
The frozen v1 artifact 14 is stale (n=2) and earlier README summaries contained
stale values; both are superseded by the deterministic v2 reports above while v1
remains untouched for historical reproduction. Known v1 issues (duplicate `qid`
identity, missing-label handling, post-hoc latency threshold, synthetic equity
method, stale artifact 14) are documented in `benchmarks/v1/README.md`.

---

## Building the paper

Requires a LaTeX distribution (TeX Live / MiKTeX) with natbib, TikZ, and
PGFPlots. The manuscript uses the standard publisher-neutral LaTeX `article`
class and the natbib `plainnat` bibliography style; it is not formatted for a
specific journal or conference.

```bash
cd paper
pdflatex manuscript.tex
bibtex   manuscript
pdflatex manuscript.tex
pdflatex manuscript.tex
```

---

## Data provenance and licensing

- **Software** (`src/`, `tests/`, legacy Python code): MIT License.
- **Paper, documentation, generated data, results, and artifacts**: CC-BY-4.0.
- **MathDial** (`benchmarks/v1/datasets/mathdial_test.csv`, Macina et al., 2023;
  https://github.com/eth-nlped/mathdial) is upstream material under CC BY 4.0
  with attribution; derived sample records retain those terms. See
  `DATA_PROVENANCE.md` for attribution, changes, and third-party notices.
- **MRBench taxonomy** is due to Maurya et al. (2025), used for evaluation only.
No API keys, `.env` files, or learner secrets are part of this repository.
