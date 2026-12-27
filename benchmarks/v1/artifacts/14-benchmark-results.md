# Artifact 14 - Benchmark Results (MRBench / MathDial, DAMR)

## Setup

- Benchmark: MRBench-style mistake-remediation instances derived from the public MathDial test set (Macina et al., 2023).
- Sample size: 2 dialogues (deterministic seed).
- Generator (tutor): `openai/gpt-oss-120b` (Groq).
- Judge panel (critics): `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, `openai/gpt-oss-120b` (Groq); labels are majority-vote consensus; applying the 8-dimension MRBench taxonomy (Maurya et al., 2025).
- Metric: Desired Annotation Match Rate (DAMR), the percentage of responses receiving the desired label per dimension.
- Systems compared: the live RAR agent (Plan-Retrieve-Reason-Reflect) vs. a plain single-prompt LLM tutor (same generator model).

## DAMR by Dimension (%)

| Dimension | Baseline LLM | RAR (ours) |
|-----------|-------------:|-----------:|
| Mistake Ident. | 100.0 | 100.0 |
| Mistake Loc. | 100.0 | 100.0 |
| Not Revealing | 0.0 | 100.0 |
| Guidance | 100.0 | 100.0 |
| Actionability | 100.0 | 100.0 |
| Coherence | 100.0 | 100.0 |
| Enc. Tone | 100.0 | 100.0 |
| Human-like | 100.0 | 100.0 |

## Reference: Published MRBench Human-Eval DAMR (Maurya et al., 2025, Table 3)

These are from the original paper (human annotation, full 192-item benchmark) and are provided for context only; they are NOT directly comparable to our LLM-judged small-sample scores, but indicate the range of the metric.

| Dimension | GPT-4 | Llama-3.1-405B | Expert (human) |
|-----------|------:|---------------:|---------------:|
| Mistake Ident. | 94.3 | 94.3 | 76.0 |
| Mistake Loc. | 84.4 | 84.4 | 63.0 |
| Not Revealing | 53.1 | 80.7 | 90.6 |
| Guidance | 76.0 | 77.1 | 67.2 |
| Actionability | 46.4 | 74.5 | 76.0 |
| Coherence | 90.2 | 91.7 | 79.2 |
| Enc. Tone | 37.5 | 16.1 | 92.2 |
| Human-like | 89.6 | 90.6 | 87.5 |

## Summary

- Mean DAMR across 8 dimensions: **RAR = 100.0%**, Baseline = 87.5%.
- The comparison of primary interest is the *within-study* RAR-vs-baseline delta, since both use the same generator and judge; this isolates the effect of the RAR architecture from the underlying model.

## Method Notes and Threats to Validity

- LLM-as-judge is an imperfect proxy for human annotation; Maurya et al. (2025) report that LLM critics correlate weakly with human labels on several pedagogical dimensions. Results should be read as indicative, not definitive.
- Small sample (n=2); confidence intervals are wide. This is a scoped empirical demonstration, not a full benchmark submission.
- Generator and judge are both hosted models on the same provider; a fully independent human evaluation remains future work.

---
*Generated: 2026-09-09T19:28:38.320344+00:00*
*Agent: Experiment Execution Agent + Statistical Analysis Agent (RAIOS)*
*Validation: empirical (live agent), LLM-judged.*