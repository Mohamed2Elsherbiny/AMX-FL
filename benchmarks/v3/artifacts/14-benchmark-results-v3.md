# Artifact 14 v3 - Benchmark Results (re-judged missing labels)

Source records: **n=42** dialogue entries from **41 unique MathDial problem IDs** (42 canonical instance IDs).

This v3 report recomputes the v2 analysis after filling the 24 previously missing baseline judge cells (source records 24 and 41) from the validated v3 re-judge supplement. Frozen `benchmarks/v1/` and `benchmarks/v2/` remain unchanged; v3 supersedes them for reporting.

## Desired Annotation Match Rate (DAMR)

| Dimension | Baseline % [95% Wilson CI] | RAR % [95% Wilson CI] | b/c | p (exact McNemar) |
|---|---:|---:|---:|---:|
| Mistake identification | 78.05 [63.29, 88.00] | 85.37 [71.56, 93.12] | 0/3 | 0.250 |
| Mistake location | 78.05 [63.29, 88.00] | 87.80 [74.46, 94.68] | 0/4 | 0.125 |
| Not revealing answer | 9.52 [3.77, 22.07] | 100.00 [91.62, 100.00] | 0/38 | <0.001 |
| Providing guidance | 87.80 [74.46, 94.68] | 100.00 [91.43, 100.00] | 0/5 | 0.062 |
| Actionability | 88.10 [75.00, 94.81] | 100.00 [91.62, 100.00] | 0/5 | 0.062 |
| Coherence | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |
| Encouraging tone | 100.00 [91.62, 100.00] | 100.00 [91.62, 100.00] | 0/0 | 1.000 |
| Human-likeness | 100.00 [91.62, 100.00] | 100.00 [91.62, 100.00] | 0/0 | 1.000 |

- Mean DAMR baseline: **79.89%**
- Mean DAMR RAR: **96.65%**
- Missing judge cells after re-judge: **0** of 2016 (0.000%).
- Re-judged supplement: 3 judge-group calls filling 24 cells at source indices [24, 41].

## Analysis policy

Empty judge labels are treated as missing (`None`), never as a category. Consensus uses available non-missing judge labels; ties/zero-label cells are explicitly excluded per dimension. The v3 re-judge filled only originally missing cells from validated external judge output; see `results/stats_summary_v3.json` for provenance, complete-case, and repeated-problem sensitivity analyses.

---
*Generated deterministically by `amxfl.evaluation` v3.0.0 from frozen v1 inputs plus the saved re-judge capture.*
