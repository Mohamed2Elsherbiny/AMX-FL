# AMX-FL 3.0 — Design Records, ADRs, and P1–P5 Implementation Status

**Status:** P0 design approved; P1 coordination/harness, P2 runtime/state/replay, P3 layered policies, P4 RAR domain/knowledge/environment adapters, and P5 offline experiments/ablations/release implemented for review  
**Date:** 2026-12-27  
**Scope:** P0 foundation and bake-off, followed by approved ADRs, the P1 capability-contract/coordination/harness slice, the P2 state manager, journal/checkpoints, execution backend port, supervised runtime, fault suite, and deterministic control replay, the P3 layered static/contextual/adaptive policy subsystem with decision explanations and adaptation promotion/rollback, the P4 RAR capability-contract workflow, versioned knowledge service, WebXR v3 adapter wrapper, and second non-WebXR test adapter, and the P5 offline E0–E4 runners, A1–A9 ablations, recorded fixtures, CLI, and reproducible release bundle.

This package turns the AMX-FL 3.0 direction into reviewable engineering and research
commitments. It is derived from the P0 project proposal (an internal design brief not
included in this publication) and a read-only audit of the AMX-FL 2.0 repository. The
design records below follow the proposal's four planes, six invariants, RQ1–RQ4, E0–E4
definitions, and P0–P5 roadmap.

## Deliverables

| Document | Purpose |
|---|---|
| [`01_ARCHITECTURE_BAKE_OFF.md`](01_ARCHITECTURE_BAKE_OFF.md) | Trade-off matrix and recommendation for coordination, state, and execution architectures. |
| [`02_ARCHITECTURE_SPEC.md`](02_ARCHITECTURE_SPEC.md) | Draft v3.0 architecture: four planes, state ownership/scopes, lifecycle, contracts, policies, replay, and the six invariants. |
| [`03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md`](03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md) | Research gap, contribution tiers, RQ1–RQ4, E0–E4 matrix, fault-injection suite, ablations, and measurement plan. |
| [`04_MIGRATION_AND_P0_P2_PLAN.md`](04_MIGRATION_AND_P0_P2_PLAN.md) | Audit of existing code, ADR plan, deterministic mock-agent harness, and P0–P2 execution gates. |
| [`05_P1_IMPLEMENTATION_STATUS.md`](05_P1_IMPLEMENTATION_STATUS.md) | What was approved and implemented in P1, verification results, and explicitly deferred work. |
| [`06_P2_IMPLEMENTATION_STATUS.md`](06_P2_IMPLEMENTATION_STATUS.md) | What was implemented in P2 (State Manager, journal/checkpoints, execution port, supervisor, replay, fault suite), verification results, fault-to-test coverage, and deferred work. |
| [`07_P3_IMPLEMENTATION_STATUS.md`](07_P3_IMPLEMENTATION_STATUS.md) | What was implemented in P3 (layered static/contextual/adaptive policies, deterministic decision records/explanations, uncertainty-aware hold/escalate, evidence provenance bridge, promotion/rollback, journal audit), verification results, and deferred work. |
| [`08_P4_IMPLEMENTATION_STATUS.md`](08_P4_IMPLEMENTATION_STATUS.md) | What was implemented in P4 (RAR capability contracts/agents/workflow, versioned knowledge service, WebXR v3 adapter wrapper, second non-WebXR adapter, shared adapter contract suite, dependency boundaries), verification results, and deferred work. |
| [`09_P5_IMPLEMENTATION_STATUS.md`](09_P5_IMPLEMENTATION_STATUS.md) | Offline P5 E0-E4 runners, A1-A9 ablation registry, deterministic result aggregation, CLI, and reproducible output layout. |
| [`adr/`](adr/) | Accepted ADR-0001 through ADR-0010 recording the approved architecture, compatibility, validation, policy, context, harness, experiments, and baseline decisions. |

## Baseline verified before drafting

- P0 historical baseline: existing test suite reported **133 passed** before the P1–P4
  implementation slices.
- Live verification on 2026-12-27: `python -m pytest -q` → **298 passed**.
- Frozen checksum manifests: `benchmarks/v1/SHA256SUMS`, `benchmarks/v2/SHA256SUMS`,
  `benchmarks/v3/SHA256SUMS`, and `legacy/SHA256SUMS` all verify unchanged.
- The external baseline archive referenced during P0 was not present in the live
  workspace environment on 2026-12-25, so it could not be reverified; the four frozen
  checksum manifests and live tests are the currently reproducible anchors.
- Live checkout reconciliation: this workspace is a git repository with baseline commit
  `b2fa8feece617902f5e3ffd6a5942ce636bbaf27`; the P0 statements that it was not a git
  repository describe the pre-existing P0 workspace snapshot, not the 2026-12-25 host.
- Live focused lint: `ruff check src/amxfl/coordination src/amxfl/runtime src/amxfl/state tests/v3`
  passes.
- Live strict typing: `mypy --strict src/amxfl/runtime src/amxfl/state src/amxfl/coordination`
  passes.

No frozen file under `benchmarks/`, `legacy/`, or `paper/` was changed by the v3 work.

## Recommendation in one page

| Decision | Recommendation | Why |
|---|---|---|
| Coordination | **Centralized deterministic coordinator as the mandatory substrate, with optional single-level bounded delegation** | Preserves one owner of lifecycle and state, keeps handoffs validated, and avoids recursive agent-created hierarchies. |
| State | **Hybrid typed/scoped state: authoritative snapshots + append-only event journal + scoped read models** | Gives transactional current state without the derivation/migration burden of full event sourcing, while retaining audit and deterministic replay. |
| Execution | **In-process async executor with durable-ready run journal and checkpoints** | Fits deterministic tests and single-process deployments now; permits a later cross-process worker without changing control semantics. |

The bake-off explicitly rejects full hierarchical agent coordination, pure unified state
without history, full event sourcing as the initial implementation, and a durable
cross-process workflow engine as a P1/P2 dependency.

## Approval and baseline record

The project owner approved the three bake-off recommendations on 2026-12-17 and chose
**not** to initialize git or commit at this stage. The ten ADRs under `docs/v3/adr/`
record the accepted decisions. The approval and implementation record is in
[`05_P1_IMPLEMENTATION_STATUS.md`](05_P1_IMPLEMENTATION_STATUS.md).

## P0 closure conditions

1. Reconcile any remaining wording differences with the proposal (the four planes, six
   invariants, RQ1–RQ4, E0–E4, and P0–P5 labels are reflected in these records). **Done.**
2. Approve the three architecture recommendations and ADR set (or record alternatives).
   **Done:** approved; ADR-0001–ADR-0010 accepted.
3. Decide the version-control baseline for P1: initialize git with a baseline commit, or
   continue with archive-only snapshots and checksum manifests. **Done at P0:** archive and
   checksum manifests were used; the later 2026-12-25 checkout is git-backed (see above).
4. Confirm that P1 starts with deterministic mock agents only and no new LLM/network
   dependencies. **Done:** P1 uses only in-process scripted/handler mock agents.

## Remaining decisions/artifacts

| Artifact or decision | Why it matters | Status |
|---|---|---|
| P0 project proposal (internal design brief) | Governing proposal. | **Resolved:** reconciled during P0; not part of the public release. |
| Version-control baseline | P1 changes need traceable baselines. | **Resolved:** archive + checksum manifests at P0; git-backed from 2026-12-25. |
| Bake-off recommendations and ADR set | Determines coordination, state, and execution semantics. | **Resolved:** approved; recorded in `docs/v3/adr/`. |
| Any proposal-referenced v3 design notes, figures, or prior source archives not under `benchmarks/`/`legacy/` | Prevents inventing requirements or silently missing frozen inputs. | Only if the proposal references them; none are required by this P0/P1 slice. |
| P2 State Manager, execution port, journals/checkpoints | Needed before adaptive policy or experiments. | **Done:** implemented and verified in P2. |
| P3 layered policies, explanations, adaptation promotion/rollback | Needed before adaptive-policy / E3–E4 evaluation. | **Done:** implemented and verified in P3. |
| P4 domain migration and adapters | Needed before RAR/WebXR reference evaluation. | **Done:** implemented and verified in P4 (end-to-end deterministic RAR workflow on the v3 architecture, knowledge service, WebXR wrapper, and second non-WebXR adapter sharing one contract suite). |
| P5 evaluation, ablations, and release artifacts | Needed after P4 review. | **Done:** implemented and verified in P5 (offline E0–E4, A1–A9 ablations, recorded fixtures, release bundle). |

All currently referenced frozen evaluation inputs (`benchmarks/v1`, `v2`, `v3`, `legacy`),
P5 fixture inputs, and the framework sources are present in the workspace.
