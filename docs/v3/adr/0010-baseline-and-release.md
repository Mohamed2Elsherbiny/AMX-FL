# ADR-0010 — Baseline and Release

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** ADR-0004

## Context

At the 2026-12-17 P0 decision, the workspace snapshot had no git repository and the owner
explicitly chose not to initialize git or commit at that stage. Existing reproducibility
relied on frozen trees, SHA-256 manifests, and the external 2026-12-15 archive.

Live-checkout reconciliation (2026-12-25): the workspace is now git-backed at commit
`b2fa8feece617902f5e3ffd6a5942ce636bbaf27`. This does not rewrite or invalidate the frozen
P0 benchmark/legacy evidence. The external 2026-12-15 archive was not present in the live
environment, so it cannot be reverified in this checkout.

## Decision

- Do **not** initialize git or create commits now. Preserve the 2.0 baseline through:
  - frozen `benchmarks/v1`, `benchmarks/v2`, `benchmarks/v3`, `legacy/` checksum manifests;
  - the external baseline archive `/home/melsherbiny/projects/VRChat-main-baseline-2026-12-15.tar.gz`
    and its recorded SHA-256;
  - existing tests (133) run before and after each milestone.
- Add v3 files without modifying existing/frozen files. Maintain a P0/P1 manifest of new
  files/checksums if release review needs one.
- Run verification gates at each milestone: full pytest suite, frozen manifest checks,
  baseline archive check when accessible, and compatibility tests for default `AMXFL()`.
- Package version bumps, top-level exports, and release archives are decided at release
  review with explicit versioning; do not infer "3.0" package metadata changes from the
  design docs alone.
- If version control is adopted later, initialize from a documented snapshot without
  rewriting historical benchmark/legacy content.

## Consequences

- No git-based traceability is available during P1; diffs rely on file manifests and
  documented change lists.
- Frozen evidence and default 2.0 behavior remain the regression anchor.
