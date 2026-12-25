# Data Provenance and Licensing

## First-party materials

Unless otherwise noted, the following are released by Mohamed Ibrahim Abdelaziz
(Independent Researcher):

- **Software** (`src/`, `tests/`, `legacy/` Python code, and all `*.py` scripts):
  MIT License (see `LICENSE`).
- **Paper, documentation, generated data, results, and artifacts** (`paper/`,
  `benchmarks/`, `docs/`, and derived reports): CC-BY-4.0 (see `LICENSE`;
  https://creativecommons.org/licenses/by/4.0/legalcode). Mixed licensing is
  summarized in `README.md`, `CITATION.cff`, and `codemeta.json`.

## Third-party materials

### MathDial

- **Source:** MathDial: A Dialogue Tutoring Dataset with Rich Pedagogical
  Properties Grounded in Math Reasoning Problems (Macina et al., 2023).
- **Repository:** https://github.com/eth-nlped/mathdial
- **File in this repository:** `benchmarks/v1/datasets/mathdial_test.csv`
  (upstream MathDial test split, preserved unchanged in the frozen v1 snapshot).
- **Upstream license:** Creative Commons Attribution 4.0 International
  (CC BY 4.0), as stated by the upstream repository.
- **Changes and derivative sample:** `benchmarks/v1/datasets/mrbench_sample.json`
  is a deterministic 100-row sample derived from MathDial by the original v1
  scripts (conversation parsing, history truncation, selection of the next tutor
  turn). It contains 88 unique problem IDs (`qid`) because MathDial problem IDs
  can appear across multiple dialogue scenarios. The v2 pipeline normalizes it
  read-only into `benchmarks/v2/datasets/mrbench_sample_v2.json` with explicit
  canonical instance IDs. Derivative MathDial content remains subject to MathDial's
  CC BY 4.0 attribution and license terms.
- **Attribution:** Macina, J., Daheim, N., Pal Chowdhury, S., Sinha, T., Kapur,
  M., Gurevych, I., & Sachan, M. (2023). MathDial: A dialogue tutoring dataset
  with rich pedagogical properties grounded in math reasoning problems.
  *Findings of EMNLP*.

### MRBench taxonomy

- The eight-dimension pedagogical evaluation taxonomy and DAMR metric are due to
  Maurya et al. (2025), "Unifying AI tutor evaluation: An evaluation taxonomy for
  pedagogical ability assessment of LLM-powered AI tutors" (NAACL 2025). They are
  used here for evaluation only; no MRBench source data are redistributed.

### Springer template files

- `paper/svjour3.cls`, `paper/spbasic.bst`, and `paper/svglov3.clo` are Springer
  journal-template files distributed for manuscript preparation; they remain
  subject to Springer's terms and are not relicensed under MIT or CC-BY-4.0.
  Confirm redistribution terms before public archival.

## Generated responses and model outputs

`benchmarks/v1/responses/benchmark_responses.json`, the derived v2 normalized
responses (`benchmarks/v2/responses/benchmark_responses_v2.json`), and the v3
re-judged responses (`benchmarks/v3/responses/benchmark_responses_v3.json`)
contain generated tutor responses, per-judge labels, consensus labels, and
latency measurements produced with hosted models (`qwen/qwen3.8-27b`,
`openai/gpt-oss-20b`, `openai/gpt-oss-120b` as recorded in the files). No live
API calls were made during the M4/M5 versioned recomputation and reconciliation.
For v3, one targeted re-judge capture was made on 2026-12-17 to fill only the 24
originally missing baseline judge cells (3 model calls for source records 24 and
41) using the legacy MRBench judge prompt; raw responses, parsed labels,
parameters, and request/response hashes are preserved in
`benchmarks/v3/rejudge/raw_judge_responses_v3.json` and `PROVENANCE.md`, with no
API key stored. Regeneration of v3 makes no network calls and is deterministic
given that saved capture. Model outputs are non-deterministic and
provider-dependent; exact reproduction of live generations or the live re-judge
capture is not guaranteed. The v2 and v3 files were recomputed deterministically
from the frozen v1 records (plus the saved v3 capture) without modifying v1.

## Frozen and versioned evidence

- `benchmarks/v1/` and `legacy/` are frozen historical snapshots with their own
  `SHA256SUMS`; they are preserved unchanged.
- `benchmarks/v2/` contains deterministically generated corrected analyses,
  missing-label disclosure, sensitivity analyses, and synthetic equity stress-test
  results. Regenerate with `PYTHONPATH=src python -m amxfl.evaluation`.
- `benchmarks/v3/` contains deterministically generated analyses that fill the 24
  originally missing baseline judge cells from the validated re-judge capture and
  recompute statistics/IRR/sensitivity; v1 and v2 remain frozen. Regenerate with
  `PYTHONPATH=src python -m amxfl.evaluation --version 3`. Captured hosted-model
  responses are non-deterministic across live re-runs; v3 conditions on the saved
  capture. See `benchmarks/v3/rejudge/PROVENANCE.md`.
- The synthetic equity stress-test is a mechanism simulation with stipulated
  invited responses, not human-subject data or evidence of observed learner
  behavior. No human-subjects data were collected for this repository.
