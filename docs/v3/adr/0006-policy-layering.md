# ADR-0006 — Policy Layering

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** ADR-0005, ADR-0007

## Context

Adaptive behavior is required, but adaptation must not become unrestricted agent autonomy
or self-granted permissions. Static prohibitions, contextual conditions, and evidence-based
selection must be distinguishable and explainable.

## Decision

- Introduce three layered policy levels:
  1. **Static:** non-negotiable constraints/permission ceilings, fail-closed, not
     overridable by higher layers.
  2. **Contextual:** deterministic conditions over typed context revisions and recorded
     evidence.
  3. **Adaptive:** versioned selection among already-permitted actions/thresholds using
     recorded inputs and uncertainty.
- Adaptive policy can never invent an action, widen scope, bypass static policy, or modify
  itself/other policies during a run.
- Every control-affecting decision records policy/rule versions, input context revisions
  and evidence references, per-rule outcomes, selected/rejected actions, uncertainty (or
  explicit unknown), and a deterministic explanation from those records.
- Missing required inputs/versions/uncertainty fail closed (`deny`/`hold`/declared
  escalation).
- Adaptation happens through offline/shadow evaluation, candidate artifact review, and
  explicit promotion to a new immutable policy version; rollback selects a prior approved
  version.
- Model-generated rationale is supplemental metadata, never the authoritative explanation.

## Consequences

- Adaptive selection remains bounded and reproducible.
- P3 implements policy layers; P1/P2 enforce permissions/scopes structurally without
  claiming adaptive policy support yet.
