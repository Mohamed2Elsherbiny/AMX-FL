# ADR-0004 — Compatibility and Versioning

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** ADR-0010

## Context

The existing 2.0 codebase has 133 passing tests, a default deterministic `AMXFL()` flow,
provider-neutral adapters, governance, and frozen v1/v2/v3/legacy evidence. A rewrite would
break behavior and history.

## Decision

- Preserve `AMXFL()` and `AMXFLSession` unchanged as the deterministic 2.0-compatible
  facade. Do not require a provider or multi-agent configuration for default usage.
- Add v3 functionality in new modules/subpackages alongside existing code:
  `coordination/`, `runtime/`, `state/`, `context/`, with minimal additive changes to
  existing packages only when required and regression-tested.
- Keep existing tests as an immutable regression suite; add v3 tests under `tests/v3/`.
- Version persisted/exchanged contracts and workflow/policy artifacts explicitly. Use new
  schemas/versions rather than mutating 2.0 contracts where semantics differ.
- Do not modify frozen `benchmarks/v1`, `benchmarks/v2`, `benchmarks/v3`, `legacy/`,
  or `paper/`. New experiments write to new versioned paths.
- Defer package version changes and top-level exports to release review; new v3 APIs are
  available from their subpackage imports first.
- Remove/deprecate 2.0 components only after P4/P5 replacement evidence and an ADR.

## Consequences

- Existing users and reproducibility artifacts remain valid.
- Some duplication exists temporarily between 2.0 and v3 contracts/flow; adaptation and
  retirement are deliberate later steps.
- Every additive change has a clear regression gate.
