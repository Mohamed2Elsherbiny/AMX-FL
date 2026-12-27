# Artifact 16 - Simulated Stress-Test for Group Equity Moderation

## Purpose

The MRBench evaluation (Artifact 14) validates turn-level pedagogical
integrity in a 1-on-1 setting. This in-silico stress-test targets the
group-level participation-equity mechanism that the 1-on-1 benchmark cannot
exercise, without requiring human trials.

## Method

- 50 synthetic 4-party transcripts with dominance imbalance.
- Archetypes: Dominant, Silent, Misconception-Prone, Balanced.
- Metric: token-weighted normalized Shannon entropy H_norm (Eq. 2).
- RAR equity policy fires when H_norm < 0.85: it invites the
  lowest-token-volume participant by name; that student then contributes.

## Results

| Metric | Value |
|--------|-------|
| Groups | 50 |
| Groups triggering RAR equity moderation | 44 |
| H_norm before (mean, SD) | 0.669 (0.159) |
| H_norm after (mean, SD) | 0.754 (0.133) |
| Mean improvement (delta H_norm) | +0.085 |
| Groups with improved equity | 40/50 |

## Interpretation

The RAR equity mechanism raises token-weighted participation entropy toward
parity by detecting dominance and directing an invitation to the lowest
contributor. Because the transcripts are synthetic and the invited student's
response is stipulated, this is a *mechanism* stress-test (does the control
loop move the equity signal as designed?), not evidence of an effect on real
learners. It complements the MRBench unit test and motivates the planned
human study.

---
*Generated: 2026-09-10T10:07:06.893481+00:00*