# v3 Re-judge Supplement Provenance

This directory records the one-time external judge capture used to fill the 24 originally missing baseline judge cells in `benchmarks/v1/responses/benchmark_responses.json` (source records 24 and 41).

## Capture metadata

- Capture file: `rejudge/raw_judge_responses_v3.json` (sha256 `16c919e6922a192ab1dce723c85b3942273eabd1bdc310b8e517ccec74cab111`).
- Re-judge version: `3.0.0`.
- Capture date: 2026-12-17.
- Endpoint: `https://api.groq.com/openai/v1/chat/completions`.
- Prompt version: `legacy_run_benchmark_judge_system_v1` (system prompt sha256 `b2058f040ca93e0ea84c32264a56578deea96126996033a3a461241ff2e5c0a3`).
- Parameters: `{"max_tokens": 4096, "seed": 0, "temperature": 0.0}`.
- The system prompt and user-message template are reconstructed exactly from `legacy/scripts/run_benchmark.py`.

## Cells filled

| Source index | qid | Side | Judge model | Call id | Response id | Reasoning tokens | Parsed labels |
|---:|---|---|---|---|---|---:|---|
| 24 | 5000928 | baseline | `openai/gpt-oss-20b` | `rejudge-r024-baseline-openai_gpt-oss-20b` | `chatcmpl-d901808f-2cba-4b60-b6a0-b7edbf07c54e` | 1167 | `{"actionability": "yes", "coherence": "yes", "human_likeness": "yes", "mistake_identification": "no", "mistake_location": "no", "providing_guidance": "yes", "revealing_of_the_answer": "yes", "tutor_tone": "encouraging"}` |
| 41 | 5000985 | baseline | `openai/gpt-oss-20b` | `rejudge-r041-baseline-openai_gpt-oss-20b` | `chatcmpl-6c87b05a-3c6c-47df-8784-29363bceaa3e` | 1444 | `{"actionability": "yes", "coherence": "to_some_extent", "human_likeness": "yes", "mistake_identification": "no", "mistake_location": "no", "providing_guidance": "yes", "revealing_of_the_answer": "yes", "tutor_tone": "encouraging"}` |
| 41 | 5000985 | baseline | `openai/gpt-oss-120b` | `rejudge-r041-baseline-openai_gpt-oss-120b` | `chatcmpl-60e09b10-b3ac-4dc9-8c48-8bd789ea0e57` | 1291 | `{"actionability": "yes", "coherence": "to_some_extent", "human_likeness": "yes", "mistake_identification": "to_some_extent", "mistake_location": "to_some_extent", "providing_guidance": "yes", "revealing_of_the_answer": "yes", "tutor_tone": "encouraging"}` |

## Validation and secret handling

- Exactly the originally missing judge groups are covered; no existing label is overwritten.
- Each raw response finished with `finish_reason=stop`, parsed as a JSON object with exactly the eight MRBench dimension keys, and matched the allowed label set for every dimension.
- Request hashes, response hashes, prompt reconstruction, and v1 response text are verified by `amxfl.evaluation.benchmark_v3` before outputs are written.
- No API key, bearer token, or authorization header is stored in the capture, derived outputs, or logs. The live runner reads the key from an environment variable or a caller-supplied file.

## Limitations

- The legacy `max_tokens=1200` setting truncated current gpt-oss reasoning output in preflight (`finish_reason=length`). The re-judge preserved the legacy prompt, temperature=0.0, endpoint, and model IDs, but raised max_tokens=4096 and recorded seed=0 so a complete JSON answer could be produced.
- Hosted reasoning models are not strictly deterministic; repeated live calls with identical parameters can yield different labels. The v3 statistics condition on the single saved capture and are deterministic given that file.
- Re-running the live capture requires a new Groq key and will overwrite this supplement only if explicitly invoked; derived outputs must then be regenerated.

## Commands

```bash
# Regenerate deterministic v3 derived outputs from frozen v1 + this capture
PYTHONPATH=src python -m amxfl.evaluation --version 3
```

- Live re-capture (only if intentionally re-judging; requires key):

```bash
PYTHONPATH=src python -m amxfl.evaluation.rejudge_v3 \
  --v1 benchmarks/v1 \
  --output benchmarks/v3/rejudge/raw_judge_responses_v3.json \
  --key-file /path/to/key
```

