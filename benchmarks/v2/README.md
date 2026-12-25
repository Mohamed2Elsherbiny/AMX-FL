# Versioned evaluation/statistics v2

This directory is generated deterministically by `amxfl.evaluation` from the frozen `benchmarks/v1/` snapshot read-only. It does not overwrite or modify v1 datasets, responses, results, or artifacts.

## Regenerate

```bash
PYTHONPATH=src python -m amxfl.evaluation
```

## Contents

- `datasets/mrbench_sample_v2.json` - v1 sample rows with canonical `instance_id`.
- `responses/benchmark_responses_v2.json` - normalized judge labels with explicit missing values and consensus status.
- `results/stats_summary_v2.json` - DAMR, Wilson CIs, exact McNemar tests, IRR, missing-label disclosure, and sensitivity analyses.
- `results/latency_summary_v2.json` - all-record primary latency summary plus disclosed legacy-threshold sensitivity.
- `results/equity_stress_summary_v2.json` - synthetic equity stress-test using metric v2.
- `artifacts/` - human-readable v2 reports 14-17.
- `MANIFEST.json` and `SHA256SUMS` - deterministic output manifest/checksums.

## Key analysis policies

- Empty judge labels are missing (`None`), never a label category.
- Consensus uses available non-missing judges; ties/zero-label cells are explicitly excluded and single-judge cells are flagged.
- Primary latency uses all records without post-hoc threshold exclusion; the legacy 3000 ms subset is sensitivity only.
- Equity metric v2 includes zero-token roster participants in the denominator and excludes tutor turns.
- Results are deterministic; no timestamps are embedded in outputs.
