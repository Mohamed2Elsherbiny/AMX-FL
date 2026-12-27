# P5 Implementation Status - E0-E4, Ablations, and Reproducible Release

**Status:** Implemented for review
**Date:** 2026-12-25
**Scope:** Offline deterministic S1 experiments and ablations. No live model/provider calls,
no human-subject claims, no changes to frozen v1-v3 evidence, and no package-version or
top-level compatibility exports.

## Implemented modules

| Path | Contents |
|---|---|
| `src/amxfl/experiments/models.py` | Versioned experiment, scenario, metric, fixture, and manifest models |
| `src/amxfl/experiments/scenarios.py` | Immutable S1 protocol/fault/policy/context catalog |
| `src/amxfl/experiments/contracts.py` | Versioned experiment-only input/output schemas |
| `src/amxfl/experiments/harness.py` | Deterministic E0-E4 runners and metric computation |
| `src/amxfl/experiments/ablations.py` | A1-A9 sandboxed ablation registry and paired runners |
| `src/amxfl/experiments/reporting.py` | Aggregated results and hashed raw/summary/manifest output |
| `src/amxfl/experiments/__main__.py` | Offline P5 CLI for comparative or ablation sweeps |
| `src/amxfl/experiments/s2.py` | Recorded model-response fixture loader and offline S2 runner |
| `src/amxfl/experiments/s3.py` | Offline RAR application fixture runner using the P4 workflow |
| `src/amxfl/experiments/process.py` | Wall-clock profiling and cross-process S1 conformance probes |
| `tests/v3/test_p5_experiments.py` | P5 determinism, sandbox, ablation, reporting, and catalog tests |

## S2 recorded-fixture support

S2 supports versioned recorded model responses without network or provider calls.
Each fixture carries provider/model/prompt provenance and explicitly marks
`live_run_performed=false`. Fixture schema, JSON format, and unique task IDs are
validated before execution.

The recorded-fixture CLI is:

```bash
python -m amxfl.experiments --suite S2 --seed 42 --output benchmarks/p5/results
```

The default fixture file is `benchmarks/p5/s2/fixtures.json`. Recorded fixtures do
not claim live model quality or establish application-quality evidence.

## Live S2 provider support

Live S2 is opt-in and never runs implicitly. It loads a custom provider class
through the existing `ModelProvider` interface, sends one configured completion
request per recorded fixture, and writes content-hashed, provenance-bearing live
results. API keys and authorization headers are never written to artifacts.

Example with a provider-neutral custom adapter:

```bash
python -m amxfl.experiments --live-s2 \
  --provider-module mypackage.provider \
  --provider-class MyModelProvider \
  --provider-config '{"api_key_env":"MY_API_KEY","base_url":"https://example.test/v1"}' \
  --live-model my-model-v1 \
  --seed 42 \
  --output benchmarks/p5/live-s2
```

Live results are separate from recorded-fixture and release artifacts. They may
contain model-dependent quality and latency and must not be interpreted as
human learning evidence.

## S3 offline RAR application support

S3 runs the existing P4 RAR workflow and applies a versioned four-dimension rubric:
mistake identification, no direct answer, reflective guidance, and actionability.
It uses deterministic P4 agents and offline fixtures only. It does not provide
human-subject learning-gain evidence, external-judge evidence, or live-model quality
evidence.

The offline RAR CLI is:

```bash
python -m amxfl.experiments --suite S3 --seed 42 --output benchmarks/p5/results
```

The default fixture file is `benchmarks/p5/s3/fixtures.json`.

## Package metadata and top-level exports

The Python distribution is versioned `3.0.0`. Existing `AMXFL` and
`AMXFLSession` exports remain unchanged; v3 runtime, coordination, state,
policy, RAR, experiment, and replay APIs are additive exports.

The CFF and CodeMeta publication metadata describe the archived
paper/reproducibility release (archive version `3.1.0`), while the Python
package and P5 release bundle remain `3.0.0`. The reviewed publication copy
uses the `3.1.0` release/archive version label but omits the superseded Zenodo
version DOI pending minting of a DOI for the reviewed release.

## Wall-clock profiling and process conformance

S1 supports an optional wall-clock profile field alongside deterministic tick cost.
Wall-clock measurements are advisory and are excluded from replay fingerprints.

The CLI also supports a parent/child process conformance probe:

```bash
python -m amxfl.experiments --cross-process \
  --worker-config E3 --worker-scenario seq_dependency --seed 42
```

The probe runs the same P5 scenario in the parent and a subprocess and compares
normalized status, metrics, and replayable control results. It does not add a
durable cross-process workflow backend, queue, lease, or worker deployment.

## Reproducible P5 release bundle

The P5 release builder writes a complete offline bundle containing S1, S2,
S3, and A1-A9 suite results:

```bash
python -m amxfl.experiments --release --seed 42 --output benchmarks/p5/release
```

The bundle contains `MANIFEST.json`, `SHA256SUMS`, `README.md`, suite
raw/summary/manifest files, and `AMXFL-P5-3.0.0.zip`. Release files use fixed
ZIP metadata, and suite hashes are recorded separately from live wall-clock
measurements. The bundle is offline-only and contains no live-provider or
human-subject evidence.

## Comparative and ablation coverage

E0-E4 reuse the deterministic S1 scenario set and remain paired by scenario and seed.
E2 is a sandbox-only uncoordinated baseline that never commits state or executes approved
framework actions. E3 and E4 use the v3 runtime substrate; adaptive behavior remains
bounded by the P3 policy subsystem.

A1-A9 are experimental configurations rather than production modes. They are registered
explicitly and paired with E2/E3/E0 where their mechanism is absent. This reports
negative and overhead findings instead of assuming every mechanism improves quality.
Each result carries its ablation ID and mechanism contract. A1/A2/A4 use the
uncoordinated or unvalidated sandbox; A3/A8/A9 use the coordinated E3 substrate; A5
uses E3 with retry policies disabled; A6 uses direct E0 execution; A7 uses the no-review
workflow path. These variants remain non-production and never grant agents state,
policy, or action authority.

## Reproducible output

The P5 CLI writes a separate versioned tree:

```text
benchmarks/p5/
  raw_runs.json
  summary.json
  MANIFEST.json
```

The manifest records framework and experiment package versions, policy/rubric versions,
seed, scenario hashes, and output artifact hashes. P5 output never overwrites
`benchmarks/v1`, `benchmarks/v2`, or `benchmarks/v3`.

Run examples:

```bash
python -m amxfl.experiments --config E0 --config E3 --config E4 --seed 42
python -m amxfl.experiments --ablation A1 --ablation A3 --seed 42
```

## Deferred

- Live S2 runs require explicit provider configuration and are not part of the
  default offline release. Live or human-subject S3 RAR comparisons remain secondary;
  no live API quality or learning-gain claim is made.
- A1-A9 mechanics can be represented by paired runners; deeper mechanism toggles require
  explicit runtime knobs and are not silently inferred.
- A durable distributed workflow backend, queue, lease, and worker deployment remain
  outside the in-process P5 suite; the process probe validates result conformance only.
- A manuscript update should cite raw P5 artifacts and disclose small-sample/model
  limitations rather than claiming human learning effects.
