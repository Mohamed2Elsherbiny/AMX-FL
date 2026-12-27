# Artifact 15 - Statistical Analysis (n=42)

## DAMR with Wilson 95% CIs and McNemar's Exact Test

Paired comparison (same items), consensus (majority-vote) labels across 3 judges.

| Dimension | Baseline % [95% CI] | RAR % [95% CI] | b/c | p (McNemar) |
|-----------|--------------------|----------------|-----|-------------|
| Mistake identification | 76.2 [61.5, 86.5] | 83.3 [69.4, 91.7] | 0/3 | 0.250 |
| Mistake location | 76.2 [61.5, 86.5] | 85.7 [72.2, 93.3] | 0/4 | 0.125 |
| Not revealing answer | 9.5 [3.8, 22.1] | 100.0 [91.6, 100.0] | 0/38 | <0.001 |
| Providing guidance | 83.3 [69.4, 91.7] | 100.0 [91.6, 100.0] | 0/7 | 0.016 |
| Actionability | 85.7 [72.2, 93.3] | 100.0 [91.6, 100.0] | 0/6 | 0.031 |
| Coherence | 97.6 [87.7, 99.6] | 100.0 [91.6, 100.0] | 0/1 | 1.000 |
| Encouraging tone | 97.6 [87.7, 99.6] | 100.0 [91.6, 100.0] | 0/1 | 1.000 |
| Human-likeness | 97.6 [87.7, 99.6] | 100.0 [91.6, 100.0] | 0/1 | 1.000 |

b = items where only Baseline met the desired label; c = items where only RAR did.

## Inter-Rater Reliability (3 LLM judges)

| Judge pair | Cohen's kappa (mean over dims) |
|------------|-------------------------------:|
| qwen3.8-27b vs gpt-oss-20b | 0.531 |
| qwen3.8-27b vs gpt-oss-120b | 0.531 |
| gpt-oss-20b vs gpt-oss-120b | 0.747 |
| **Mean pairwise** | **0.603** |

Krippendorff's alpha (nominal, all 3 judges): **0.920**.

---
*Generated: 2026-09-10T08:29:37.133938+00:00*