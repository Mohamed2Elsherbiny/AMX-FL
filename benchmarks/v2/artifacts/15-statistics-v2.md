# Artifact 15 v2 - Statistical Analysis

Primary analysis: n=42 records / 41 unique problem IDs. All estimates use available-judge consensus with missing labels skipped.

## DAMR with Wilson 95% CIs and exact McNemar tests

| Dimension | n paired | Baseline % [95% CI] | RAR % [95% CI] | b/c | p |
|---|---:|---:|---:|---:|---:|
| Mistake identification | 41 | 78.05 [63.29, 88.00] | 85.37 [71.56, 93.12] | 0/3 | 0.250 |
| Mistake location | 41 | 78.05 [63.29, 88.00] | 87.80 [74.46, 94.68] | 0/4 | 0.125 |
| Not revealing answer | 42 | 9.52 [3.77, 22.07] | 100.00 [91.62, 100.00] | 0/38 | <0.001 |
| Providing guidance | 41 | 85.37 [71.56, 93.12] | 100.00 [91.43, 100.00] | 0/6 | 0.031 |
| Actionability | 42 | 85.71 [72.16, 93.28] | 100.00 [91.62, 100.00] | 0/6 | 0.031 |
| Coherence | 42 | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |
| Encouraging tone | 41 | 100.00 [91.43, 100.00] | 100.00 [91.43, 100.00] | 0/0 | 1.000 |
| Human-likeness | 42 | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |

## Inter-rater reliability (missing judge cells excluded)

| Judge pair | Mean Cohen's kappa | Valid label pairs |
|---|---:|---:|
| qwen3.8-27b vs gpt-oss-20b | 0.505 | 656 |
| qwen3.8-27b vs gpt-oss-120b | 0.483 | 664 |
| gpt-oss-20b vs gpt-oss-120b | 0.890 | 656 |

- Mean pairwise Cohen's kappa: **0.6261**
- Krippendorff's alpha (nominal, units used=664, skipped=8): **0.9204**

## Missing-label disclosure

- Missing judge cells: 24 / 2016.
- Consensus status counts: `{'majority': 660, 'single_judge': 8, 'tie': 4}`.
- `md:5000928:6f90a3569c11` (baseline): 8 missing cells, missing judges ['openai/gpt-oss-20b'], incomplete judges [].
- `md:5000985:0020920d45a8` (baseline): 16 missing cells, missing judges ['openai/gpt-oss-120b', 'openai/gpt-oss-20b'], incomplete judges [].

## Sensitivity analyses

| Analysis | n | Baseline mean | RAR mean | Mean kappa | Alpha |
|---|---:|---:|---:|---:|---:|
| Primary available-judge | 42 | 78.99 | 96.65 | 0.6261 | 0.9204 |
| Complete-case judges | 40 | 80.46 | 96.47 | 0.6256 | 0.9205 |
| Exclude repeated qid | 41 | 79.10 | 97.19 | 0.6261 | 0.9204 |

---
*Generated deterministically by `amxfl.evaluation` v2.0.0.*
