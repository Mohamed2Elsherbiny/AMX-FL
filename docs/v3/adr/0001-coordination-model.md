# ADR-0001 — Coordination Model

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner (bake-off recommendations approved)  
**Related:** `docs/v3/01_ARCHITECTURE_BAKE_OFF.md`, `docs/v3/02_ARCHITECTURE_SPEC.md`

## Context

AMX-FL 3.0 must coordinate heterogeneous agents without allowing free-form agent chatter,
recursive agent-created hierarchies, or multiple owners of lifecycle and state. The proposal
requires sequential delegation, parallel execution, review and verification, and
conditional escalation, with every handoff validated.

## Decision

- Use a **centralized deterministic coordinator** as the mandatory substrate. It owns
  workflow lifecycle, protocol execution, task-contract creation, handoff validation,
  conflict resolution, and final outcomes.
- Support **single-level bounded delegation** as an explicit predeclared composite
  subworkflow contract. A delegated subworkflow inherits one parent run, narrowed
  permissions/scopes, reduced deadline/budget, and returns one validated result.
- Prohibit recursive delegation and agent-created tasks/agents in P1/P2. Deeper delegation
  requires a new ADR and concrete need.
- Execute the four initial protocols as coordinator-driven workflow declarations:
  sequential delegation, parallel fan-out/join, review-verification, and conditional
  escalation. Unresolved conflicts end in `HELD`, not agent debate.
- Agents never call one another and receive no peer addresses or workflow control APIs.

## Consequences

- One lifecycle owner and one handoff path simplify replay, containment, and invariant
  enforcement.
- Composite workflows are possible through a narrow delegation contract without
  hierarchical autonomy.
- Future recursive/hierarchical coordination requires explicit contract, permission,
  budget, and replay design rather than incremental agent autonomy.
