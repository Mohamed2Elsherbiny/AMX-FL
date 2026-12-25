# ADR-0007 — Context and Provenance

**Status:** Accepted  
**Date:** 2026-12-17  
**Deciders:** Project owner  
**Related:** ADR-0002, ADR-0005

## Context

Agents should receive only the context needed for their task, with explicit provenance and
no ambient access to learner PII or all session history. Observability must be useful for
audit/replay without leaking content.

## Decision

- Agents receive immutable, task-scoped `ContextView`/`ScopedContext` objects assembled
  from declared state scopes only. Views record scope/revision references and exclusion or
  redaction reasons at assembly time.
- Context assembly filters by the task contract's permitted scope; no implicit broad
  session/learner snapshot is passed to v3 agents.
- Evidence items and state values carry observed/inferred/system provenance, source, and
  confidence where applicable.
- Traces and journals store content-minimized metadata, hashes, contract/version IDs, and
  causal links—not raw learner text, secrets, or tokens. Raw content remains in governed
  storage.
- Governance authentication/consent/scopes and retention/erasure integrate at adapter and
  policy boundaries. Erasure deletes governed content and appends a content-minimized
  tombstone.
- P1 implements scoped read views and safe hash/detail traces; full context assembly,
  policy explanation records, and journal provenance land in P2/P3.

## Consequences

- Least-privilege context and privacy behavior are testable at the contract boundary.
- Replay uses references and hashes plus recorded outputs rather than copying sensitive
  content into logs.
