# Artifact 17 - RAR Latency Profile

Per-stage wall-clock latency recovered from the 42-item benchmark run,
retaining the 5 runs executed during un-throttled windows (each LLM stage
<= 3 s; runs whose stages folded in a rate-limit backoff were
excluded). Generator: `openai/gpt-oss-120b` (Groq hosted inference).

| Stage | Mean (ms) | Median (ms) | SD (ms) |
|-------|----------:|------------:|--------:|
| Plan | 1167 | 1066 | 181 |
| Retrieve (local lookup) | 0.0 | 0.0 | 0.0 |
| Reason | 1293 | 1317 | 94 |
| Reflect | 1510 | 1485 | 333 |
| **Total** | **3970** | **3875** | 456 |

Retrieve is a local table lookup (no network), so its latency is negligible.
The three sequential LLM stages dominate. The measured total exceeds the
1.5--2.0 s conversational ideal because the stages run sequentially against a
shared hosted endpoint; Section~8 discusses mitigations (stage fusion, a
smaller/quantized plan model, and speculative pre-drafting) that bring the
critical path within the target.

---
*Generated: 2026-09-10T10:07:07.028433+00:00*