# ADR-0009 — Experiments

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** `docs/v3/03_RESEARCH_GAP_AND_EXPERIMENTAL_PLAN.md`

## Context

The research contribution must be demonstrated through controlled comparisons and ablations,
not component integration claims or large early datasets.

## Decision

- Use the proposal-aligned configurations: **E0** direct single-agent, **E1**
  deterministic single-agent orchestration, **E2** uncoordinated multi-agent (sandboxed
  experimental baseline), **E3** coordinated agents without adaptive policies, **E4** full
  AMX-FL 3.0.
- Hold tasks, roster for E2–E4, prompts/models, budgets, seeds, rubrics, and fault schedules
  constant where the configuration permits; report E0/E1 as baselines, not causal
  "agent count" effects.
- Primary evidence comes from deterministic mock-agent scenarios (S1), fault injection, and
  ablations. Add small controlled model-backed (S2) and RAR reference (S3) suites in P5
  without modifying frozen v1/v2/v3 evidence.
- Primary endpoints: invariant violations (zero for E3/E4; any is a defect), handoff
  validity, recovery correctness, replay match, trace completeness, task quality; report
  latency/tokens/cost/scaling as trade-offs.
- Report negative/neutral ablation results. A finite zero-violation run is evidence, not
  proof of absolute safety.
- Literature review validates the provisional gap before priority claims.

## Consequences

- Experiments remain reproducible and affordable at P1/P2 and can scale later.
- Claims stay bounded by measured evidence and disclosed limitations.
