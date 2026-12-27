# Versioned evaluation/statistics v3

This directory is generated deterministically by `amxfl.evaluation` from the frozen `benchmarks/v1/` snapshot read-only plus the saved v3 re-judge capture `rejudge/raw_judge_responses_v3.json`. It does not modify `benchmarks/v1/` or `benchmarks/v2/`.

## Why v3 exists

v2 disclosed 24 missing judge cells in baseline responses at source indices 24 and 41. v3 fills only those originally missing cells from validated Groq judge responses using the legacy MRBench judge prompt semantics, then recomputes the v2 statistics, reliability, sensitivity analyses, and artifacts. Latency and synthetic equity analyses are label-independent and are carried forward unchanged in substance (recomputed with v3 versioning).

## Regenerate

```bash
PYTHONPATH=src python -m amxfl.evaluation --version 3
```

The live API capture is not run by regeneration; it is a preserved input. Regeneration validates the capture and fails closed on any mismatch.

## Contents

- `rejudge/raw_judge_responses_v3.json` - preserved raw responses, parsed labels, prompt hashes, request/response hashes, and parameters (no secrets).
- `rejudge/PROVENANCE.md` - human-readable capture provenance and limitations.
- `datasets/mrbench_sample_v3.json` - v1 sample rows with canonical `instance_id` and v3 schema version.
- `responses/benchmark_responses_v3.json` - normalized per-judge labels with rejudged cells filled.
- `results/stats_summary_v3.json` - DAMR, Wilson CIs, exact McNemar tests, IRR, re-judge provenance, and sensitivity analyses.
- `results/latency_summary_v3.json` - all-record primary latency plus disclosed legacy-threshold sensitivity.
- `results/equity_stress_summary_v3.json` - synthetic equity stress-test using metric v2.
- `artifacts/` - human-readable v3 reports 14-17.
- `MANIFEST.json` and `SHA256SUMS` - deterministic output manifest/checksums.

## Key analysis policies

- Empty judge labels are treated as missing (`None`), never as a category; v3 fills only the originally missing cells and overwrites none.
- Consensus uses available non-missing judges; ties/zero-label cells are explicitly excluded and single-judge cells are flagged.
- Re-judge provenance is preserved and validated before any derived output is written.
- Hosted reasoning models are not strictly deterministic; v3 conditions on the saved capture and discloses this limitation.
- Primary latency uses all records without post-hoc threshold exclusion; the legacy 3000 ms subset is sensitivity only.
- Equity metric v2 includes zero-token roster participants in the denominator and excludes tutor turns.
- Results are deterministic given the saved capture; no new timestamps are embedded by regeneration.
