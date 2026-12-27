# Frozen benchmark/evidence snapshot v1 (2026-12-15)

This directory is an **immutable historical baseline** from the original RAR
reproducibility repository. Do not edit files here in place. New samples,
metrics, analyses, and reports must be written under new versioned paths
(e.g. `benchmarks/v2/`) with an explicit manifest.

## Contents

- `datasets/mathdial_test.csv` — upstream MathDial test split (CC BY 4.0; Macina et al., 2023).
- `datasets/mrbench_sample.json` — original deterministic 100-item sample (88 unique `qid`; no `instance_id`).
- `responses/benchmark_responses.json` — original 42 records / 41 unique `qid`; known missing judge label blocks at indices 24 and 41.
- `results/` — original `stats_summary.json`, `multiparty_results.json`, `latency_results.json`.
- `artifacts/` — original reports 14–17. **Artifact 14 is stale (n=2)** and does not match the 42-record data.
- `SHA256SUMS` — checksums of frozen files relative to this directory.

## Known issues (preserved, not repaired)

- Duplicate-problem identity (`qid`) ambiguity and resume behavior.
- Missing judge labels / non-disclosure of fallback judge counts; κ treats `""` as a category.
- Equity metric denominator/single-speaker issues; live evaluation counts TUTOR turns.
- Latency report selects 5/42 runs by post-hoc 3000 ms threshold.
- Synthetic equity stress-test is a mechanism simulation with a stipulated invited reply.

These files are retained for historical reproduction only; current framework
code and versioned analyses live under `src/amxfl/` and `benchmarks/v2+/`.
