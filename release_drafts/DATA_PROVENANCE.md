# Data Provenance and Licensing

## First-party materials

Unless otherwise noted, the following are released by the authors:

- **Software** (`code/` and all `*.py` scripts): MIT License (see `LICENSE`).
- **Paper, generated data, and artifacts** (`paper/`, `data/mrbench_sample.json`,
  `data/benchmark_responses.json`, `data/results/`, `artifacts/`): CC-BY-4.0 (see
  `LICENSE`; https://creativecommons.org/licenses/by/4.0/legalcode).

## Third-party materials

### MathDial

- Source: MathDial: A Dialogue Tutoring Dataset with Rich Pedagogical Properties
  Grounded in Math Reasoning Problems (Macina et al., 2023).
- Repository: https://github.com/eth-nlped/mathdial
- File in this repository: `data/mathdial_test.csv` (test split, retrieved upstream).
- Upstream license: **Creative Commons Attribution 4.0 International (CC BY 4.0)**
  (as stated in the upstream repository README).
- Changes: `data/mrbench_sample.json` is derived by the authors from MathDial rows
  using `code/scripts/prepare_benchmark.py` (conversation parsing, history
  truncation, selection of next tutor turn). It remains subject to the MathDial
  attribution/license terms as a derivative dataset; the authors' own additions are
  released under CC-BY-4.0 to the extent permitted.
- Attribution: Macina, J., Daheim, N., Pal Chowdhury, S., Sinha, T., Kapur, M.,
  Gurevych, I., & Sachan, M. (2023). MathDial: A dialogue tutoring dataset with rich
  pedagogical properties grounded in math reasoning problems. Findings of EMNLP.

### MRBench taxonomy

- The eight-dimension pedagogical evaluation taxonomy and DAMR metric are due to
  Maurya et al. (2025), "Unifying AI tutor evaluation: An evaluation taxonomy for
  pedagogical ability assessment of LLM-powered AI tutors" (NAACL 2025), used for
  evaluation only; no MRBench source data are redistributed here.

### Springer template files

- `paper/svjour3.cls`, `paper/spbasic.bst`, `paper/svglov3.clo` are Springer
  journal-template files distributed for manuscript preparation; they remain subject
  to Springer's terms and are not relicensed under MIT or CC-BY-4.0. Confirm
  redistribution terms before public archival.

## Generated responses and model outputs

`data/benchmark_responses.json` contains generated tutor responses, per-judge labels,
consensus labels, and latency measurements produced with hosted Groq models
(`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`) on [DATE/VERSION].
Prompts and evaluation code are included in `code/scripts/`. These generated records
are released under CC-BY-4.0 to the extent copyright or similar rights subsist; no
warranty is provided and model outputs are non-deterministic and provider-dependent.
