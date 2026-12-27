# M4 Implementation Record — Versioned Evaluation and Statistics v2

**Date:** 2026-12-15  
**Scope:** Deterministic corrected evaluation/statistics pipeline writing new
versioned outputs under `benchmarks/v2/` without modifying frozen
`benchmarks/v1/`, `legacy/`, or `paper/`.

---

## 1. Modules (`src/amxfl/evaluation/`)

| Module | Contents |
|---|---|
| `statistics.py` | Standard-library-only deterministic statistics: Wilson score 95% CI, exact two-sided McNemar test, missing-safe nominal Cohen's κ, nominal Krippendorff's α, type-7 linear quantile, and numeric summary statistics (mean, median, population SD, min, max, P90, P95). |
| `equity_v2.py` | Metric `equity_token_metric@2.0.0` and stress-test `2.0.0`: token-weighted normalized Shannon entropy over an explicit roster, retaining zero-token participants in the denominator, excluding tutor/moderator/system roles and non-roster speakers, deterministic synthetic 4-party group generation, invitation-to-lowest-contributor mechanism, and explicit simulation caveat that the invited reply is stipulated rather than observed human behavior. |
| `benchmark_v2.py` | Read-only v1 snapshot loader, canonical instance IDs, normalized responses with explicit missing judge labels/consensus status, DAMR/Wilson/McNemar/IRR analysis, missing-label disclosure, complete-case and repeated-problem sensitivity analyses, all-record primary latency with legacy-threshold sensitivity, synthetic equity summary, deterministic Markdown artifacts 14–17, `MANIFEST.json`, and `SHA256SUMS`. |
| `__main__.py` | CLI: `PYTHONPATH=src python -m amxfl.evaluation` (optional `--input` / `--output`). |

---

## 2. Corrections relative to frozen v1

1. **Instance identity:** v2 sample and responses carry canonical
   `instance_id` values (`md:<qid>:<fingerprint>`) and source row/record indices.
   The duplicate problem `qid 6000063` at source indices 33–34 is disclosed as
   two canonical instances sharing one MathDial problem ID; a sensitivity
   analysis keeps the first record per problem ID (n=41).
2. **Missing judge labels:** empty strings are normalized to `None`, never a
   category. Cohen's κ skips incomplete pairs; Krippendorff's α uses pairable
   units only. Consensus uses available non-missing judge labels; ties and
   zero-label cells become explicit `None` and are excluded per dimension;
   single-judge cells are flagged `single_judge`, not called consensus. All
   missing cells and affected records are disclosed in the JSON and artifact 15.
3. **Sensitivity analyses:** primary available-judge analysis (n=42), complete-
   case judge analysis (n=40), and first-record-per-problem analysis (n=41) are
   all reported.
4. **Latency selection:** primary latency uses all 42 records with no post-hoc
   exclusion; the legacy ≤3000 ms subset (n=5) is reported only as a disclosed
   sensitivity subset. Missing cost fields are reported as
   `not_available_in_v1_records` and never estimated or fabricated.
5. **Equity metric v2:** all roster participants remain in the denominator,
   tutor turns are excluded, and the metric version is explicit. v1 results are
   referenced in the summary as a comparison and remain untouched.
6. **Stale artifact 14:** v2 writes regenerated artifacts 14–17 under
   `benchmarks/v2/artifacts/`; the frozen stale v1 artifact 14 remains frozen
   for historical reproduction.

---

## 3. Generated outputs (`benchmarks/v2/`)

- `datasets/mrbench_sample_v2.json` — 100 normalized sample rows with canonical
  `instance_id` values (88 unique problem IDs).
- `responses/benchmark_responses_v2.json` — 42 normalized records (42 canonical
  instances, 41 unique problem IDs) with explicit per-judge labels, consensus
  labels/status/vote counts, available/missing/incomplete judge IDs, and
  per-record missing cell counts.
- `results/stats_summary_v2.json` — primary DAMR statistics, 95% Wilson CIs,
  exact McNemar p-values, IRR, missing-label summary, and sensitivity analyses.
- `results/latency_summary_v2.json` — all-record primary stage/total summaries
  and legacy-threshold sensitivity.
- `results/equity_stress_summary_v2.json` — deterministic synthetic stress-test
  summary with metric version and v1 reference.
- `artifacts/14-benchmark-results-v2.md`, `15-statistics-v2.md`,
  `16-multiparty-equity-v2.md`, `17-latency-v2.md`.
- `README.md`, `MANIFEST.json`, and `SHA256SUMS` (verify with
  `cd benchmarks/v2 && sha256sum -c SHA256SUMS`).

Outputs contain no timestamps and are byte-deterministic across runs.

---

## 4. Verification

- `PYTHONPATH=src .venv/bin/python -m amxfl.evaluation` regenerated
  `benchmarks/v2/` deterministically.
- `cd benchmarks/v2 && sha256sum -c SHA256SUMS` passes; generation into two
  temporary directories yields identical bytes and matches checked-in outputs.
- Frozen `benchmarks/v1/` and `legacy/` manifests pass unchanged.
- Tests added: `tests/unit/test_evaluation_statistics.py`,
  `tests/unit/test_equity_v2.py`, and
  `tests/integration/test_evaluation_v2.py`.
- Full suite: **133 passed, 0 failed** (see M5 record for final unified run
  after release reconciliation).


---

## 5. v3 targeted re-judge supplement (2026-12-17)

`benchmarks/v3/` is a new deterministic versioned analysis that preserves
`benchmarks/v1/` and `benchmarks/v2/` unchanged and fills only the 24 originally
missing baseline judge cells (source records 24 and 41).

- `src/amxfl/evaluation/rejudge_v3.py` reconstructs the exact legacy
  `JUDGE_SYSTEM` and user-message template from
  `legacy/scripts/run_benchmark.py`, enumerates only fully missing judge groups,
  invokes the Groq endpoint with `temperature=0.0`, `max_tokens=4096`, `seed=0`
  (legacy prompt/semantics preserved; `max_tokens` raised because 1200 truncated
  current reasoning-model JSON), and validates every reply against the exact
  eight-dimension allowed-label schema. The capture contains no API key,
  bearer token, or authorization header.
- `benchmarks/v3/rejudge/raw_judge_responses_v3.json` stores the 3 raw calls
  (24 cells) with request/response hashes, response IDs, usage/reasoning token
  counts, and parsed labels. `benchmarks/v3/rejudge/PROVENANCE.md` records
  parameters, validation, and limitations (hosted reasoning-model
  non-determinism).
- `src/amxfl/evaluation/benchmark_v3.py` validates the capture fail-closed
  against the v1 missing-cell map and exact prompts, applies only missing-cell
  overrides, recomputes v2-style statistics/IRR/sensitivity, and writes the
  deterministic v3 tree (datasets, responses, stats, latency, synthetic equity,
  artifacts 14–17, README, MANIFEST, SHA256SUMS).
- CLI: `PYTHONPATH=src python -m amxfl.evaluation --version 3` (v2 default
  behavior unchanged).

v3 headline results: n=42 records / 41 unique qids; missing judge cells
0/2,016; mean DAMR baseline **79.89%** → RAR **96.65%**; mean pairwise Cohen's
κ **0.623**; Krippendorff α **0.9044**; complete-case n=42; repeated-qid
sensitivity n=41 (80.02% → 97.19%). Latency and synthetic equity are
label-independent and recomputed with v3 versioning (legacy ≤3000 ms subset
remains n=5 sensitivity only; cost remains unavailable; equity remains a
synthetic simulated mechanism test).

Tests added: `tests/unit/test_rejudge_v3.py` and
`tests/integration/test_evaluation_v3.py` (determinism, checked-in tree match,
only-missing-cell override check, recomputed stats/IRR, artifacts/provenance,
tamper rejection, secret-marker scan). Frozen v1/v2/legacy checksums verify.
Full suite: **133 passed, 0 failed**.
