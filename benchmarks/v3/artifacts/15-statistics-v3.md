# Artifact 15 v3 - Statistical Analysis

Primary analysis: n=42 records / 41 unique problem IDs. All estimates use available-judge consensus with missing labels skipped.

## DAMR with Wilson 95% CIs and exact McNemar tests

| Dimension | n paired | Baseline % [95% CI] | RAR % [95% CI] | b/c | p |
|---|---:|---:|---:|---:|---:|
| Mistake identification | 41 | 78.05 [63.29, 88.00] | 85.37 [71.56, 93.12] | 0/3 | 0.250 |
| Mistake location | 41 | 78.05 [63.29, 88.00] | 87.80 [74.46, 94.68] | 0/4 | 0.125 |
| Not revealing answer | 42 | 9.52 [3.77, 22.07] | 100.00 [91.62, 100.00] | 0/38 | <0.001 |
| Providing guidance | 41 | 87.80 [74.46, 94.68] | 100.00 [91.43, 100.00] | 0/5 | 0.062 |
| Actionability | 42 | 88.10 [75.00, 94.81] | 100.00 [91.62, 100.00] | 0/5 | 0.062 |
| Coherence | 42 | 97.62 [87.68, 99.58] | 100.00 [91.62, 100.00] | 0/1 | 1.000 |
| Encouraging tone | 42 | 100.00 [91.62, 100.00] | 100.00 [91.62, 100.00] | 0/0 | 1.000 |
| Human-likeness | 42 | 100.00 [91.62, 100.00] | 100.00 [91.62, 100.00] | 0/0 | 1.000 |

## Inter-rater reliability (missing judge cells excluded)

| Judge pair | Mean Cohen's kappa | Valid label pairs |
|---|---:|---:|
| qwen3.8-27b vs gpt-oss-20b | 0.502 | 672 |
| qwen3.8-27b vs gpt-oss-120b | 0.490 | 672 |
| gpt-oss-20b vs gpt-oss-120b | 0.876 | 672 |

- Mean pairwise Cohen's kappa: **0.623**
- Krippendorff's alpha (nominal, units used=672, skipped=0): **0.9044**

## Missing-label disclosure

- Missing judge cells: 0 / 2016.
- Consensus status counts: `{'majority': 669, 'tie': 3}`.
- No missing judge cells remain after the v3 re-judge.

## v3 re-judge supplement

- Capture file: `benchmarks/v3/rejudge/raw_judge_responses_v3.json` (sha256 `16c919e6922a192ab1dce723c85b3942273eabd1bdc310b8e517ccec74cab111`).
- Capture date: 2026-12-17; endpoint: `https://api.groq.com/openai/v1/chat/completions`.
- Calls: 3 filling 24 cells at source record indices [24, 41].
- Models: `['openai/gpt-oss-120b', 'openai/gpt-oss-20b']`.
- Parameters: `{'max_tokens': 4096, 'seed': 0, 'temperature': 0.0}`; prompt version `legacy_run_benchmark_judge_system_v1` (sha256 `b2058f040ca93e0ea84c32264a56578deea96126996033a3a461241ff2e5c0a3`).
- Limitation: Hosted reasoning models are not strictly deterministic; repeated live calls with identical parameters can yield different labels.
- Limitation: The legacy max_tokens=1200 truncated current gpt-oss reasoning output; re-judge used max_tokens=4096 with seed=0 while preserving the legacy prompt, temperature=0.0, endpoint, and model IDs.
- Limitation: v3 statistics condition on the single saved capture; rerunning the live capture can change labels and requires regenerating v3.

## Sensitivity analyses

| Analysis | n | Baseline mean | RAR mean | Mean kappa | Alpha |
|---|---:|---:|---:|---:|---:|
| Primary available-judge | 42 | 79.89 | 96.65 | 0.623 | 0.9044 |
| Complete-case judges | 42 | 79.89 | 96.65 | 0.623 | 0.9044 |
| Exclude repeated qid | 41 | 80.02 | 97.19 | 0.623 | 0.9044 |

---
*Generated deterministically by `amxfl.evaluation` v3.0.0.*
