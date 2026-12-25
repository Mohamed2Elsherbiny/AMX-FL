# Artifact 16 v3 - Simulated Stress-Test for Group Equity Moderation

## Method

- Synthetic groups: 50 (seed=2025, group seeds=1000+).
- Metric: `equity_token_metric@2.0.0`; threshold=0.85.
- All roster participants remain in the denominator, including zero-token participants.
- Tutor turns are excluded from learner participation.
- **This is a synthetic mechanism stress-test only.** The invited learner's reply is stipulated, not observed human behavior.
- Judge-label re-judging in v3 does not affect this label-independent analysis.

## Results

| Metric | Value |
|---|---:|
| Groups | 50 |
| Groups triggering equity moderation | 50 |
| H_norm before mean (SD) | 0.6083 (0.1340) |
| H_norm after mean (SD) | 0.7423 (0.1254) |
| Mean delta | +0.1341 |
| Groups improved | 50/50 |

## Method changes from v1

- all roster participants remain in denominator including zero-token contributors
- tutor/system turns excluded from learner participation
- explicit metric version recorded
- v1 frozen results preserved untouched under benchmarks/v1

---
*Generated deterministically by `amxfl.evaluation` v3.0.0; metric `equity_token_metric@2.0.0`.*
