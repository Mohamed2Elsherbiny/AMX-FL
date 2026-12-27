# Artifact 14 v2 - Benchmark Results (versioned recomputation)

Source records: **n=42** dialogue entries from **41 unique MathDial problem IDs** (42 canonical instance IDs).

This v2 report is computed from the frozen v1 records read-only. It supersedes the stale n=2 v1 artifact 14 for reporting, while the v1 file remains frozen under `benchmarks/v1/`.

## Desired Annotation Match Rate (DAMR)

| Dimension | Baseline % [95% Wilson CI] | RAR % [95% Wilson CI] | b/c | p (exact McNemar) |
|---|---:|---:|---:|---:|
| Mistake identification | 78.05 [63.29, 88.00] | 85.37 [71.56, 93.12] | 0/3 | 0.250 |
| Mistake location | 78.05 [63.29, 88.00] | 87.80 [74.46, 94.68] | 0/4 | 0.125 |
| Not revealing answer | 9.52 [3.77, 22.07] | 100.00 [91.62, 100.00] | 0/38 | <0.001 |
| Providing guidance | 85.37 [71.56, 93.12] | 100.00 [91.43, 100.00] | 0/6 | 0.031 |
| Actionability | 85.71 [72.16, 93.28] | 100.00 [91.62, 100.00] | 0/6 | 0.031 |
| Coherence | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |
| Encouraging tone | 100.00 [91.43, 100.00] | 100.00 [91.43, 100.00] | 0/0 | 1.000 |
| Human-likeness | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |

- Mean DAMR baseline: **78.99%**
- Mean DAMR RAR: **96.65%**
- Missing judge cells: **24** of 2016 (1.191%).

## Analysis policy

Empty judge labels are treated as missing (`None`), never as a category. Consensus uses available non-missing judge labels; ties/zero-label cells are explicitly excluded per dimension. See `results/stats_summary_v2.json` for complete-case and repeated-problem sensitivity analyses.

---
*Generated deterministically by `amxfl.evaluation` v2.0.0.*
