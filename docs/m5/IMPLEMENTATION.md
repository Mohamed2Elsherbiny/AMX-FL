# M5 Implementation Record — WebXR Gateway, Governance, and Release Reconciliation

**Date:** 2026-12-15  
**Scope:** Transport-agnostic WebXR gateway/adapter, fail-closed learner-data
governance (auth, consent, retention, redaction, export/erasure, audit), optional
framework integration, and public release metadata/documentation reconciliation.
No external publication, DOI minting, or secret use was performed.

---

## 1. Learner-data governance (`src/amxfl/governance/`)

| Module | Contents |
|---|---|
| `models.py` | Strict models: `Principal`, `ConsentRecord` (scopes, session scope, granted/expiry/revocation), `DataGovernancePolicy`, content-minimized `GovernanceAuditEvent`, and `GovernanceError` with stable reason codes. |
| `auth.py` | `TokenAuthenticator` stores only SHA-256 digests, validates via constant-time comparison over all entries, returns defensive principal copies, and exposes no plaintext tokens in repr/serialization. |
| `service.py` | `ConsentRegistry` (async-safe grant/register/revoke/get/validate/list) and `LearnerDataGovernor`: bearer authentication with audit, explicit consent validation (required consent default, scopes, expiry, revocation, learner/session binding), role/self authorization, recursive sensitive-metadata redaction with removal counts (never values), learner export/erasure, retention purge by `updated_at` cutoff, and audit-log access. |
| `__init__.py` | Public governance exports. |

Fail-closed behavior: missing/invalid credentials, missing/expired/revoked
consent, wrong learner/session, missing scopes, unauthenticated access, and
missing store capabilities raise `GovernanceError` or `ConfigurationError`.
Audit events never store learner text, metadata values, tokens, or secrets.
Default retention/consent TTL is 30 days and is configurable via policy.

---

## 2. Optional framework integration and store support

- `AMXFL` and `AMXFLSession` accept an optional `governor` (`LearnerDataGovernor`).
  When present, `AMXFLSession.process` authorizes every learner turn with
  `principal` and `consent_id` and redacts request metadata before constructing
  the turn; missing/invalid governance fails closed before orchestration.
- When no governor is supplied, existing default behavior is unchanged.
- `InMemorySessionStore` adds `list_sessions`, `delete_session`, and
  `erase_learner` (removes learner state, learner-role turns, participant
  entries, and group participation distribution entries) to support retention
  purge and learner erasure. Existing store APIs are unchanged.
- `src/amxfl/__init__.py` re-exports governance and WebXR gateway types.

---

## 3. WebXR gateway/adapter (`src/amxfl/integration/webxr.py`)

- Transport-agnostic: no FastAPI/WebSocket/provider dependency. A host transport
  passes a typed `WebXRMessage` or decoded mapping to
  `WebXRGateway.handle(connection_id, message)` and sends the returned typed
  `WebXROutbound` back to the client.
- Typed message types: `join`, `chat`, `leave`, `ping`; outbound types: `joined`,
  `response`, `left`, `pong`, `error`.
- `join` requires a valid token and explicit active consent. New sessions require
  a `learning_objective`; existing sessions reconnect idempotently (with
  serialized join handling for concurrent joins) and preserve history/turn count.
  Non-participants are rejected on existing sessions.
- `chat` enforces connection/session/learner binding, non-empty text, and live
  consent/deterministic authorization on every turn; metadata is redacted before
  orchestration. Failures return content-minimized error envelopes and never echo
  tokens, raw validation payloads, or learner text.
- `leave`/`ping` manage connection cleanup; `purge_expired` and `erase_learner`
  disconnect affected connections. Each connection is isolated, per-session
  orchestration locks preserve turn isolation under concurrency, and token
  fields are excluded from message repr.

---

## 4. Release reconciliation

- `CITATION.cff`: public author identity (`Mohamed Ibrahim Abdelaziz`,
  Independent Researcher, ORCID `0009-0008-9652-2159`, email), archive version
  `3.1.0` (date `2026-12-27`), repository URL, dual `MIT` and `CC-BY-4.0`
  license identifiers, no anonymous placeholder, and preferred-citation without
  "under review". No Zenodo DOI is asserted for this reviewed release; a new
  version DOI will be minted when it is archived.
- `.zenodo.json`: Zenodo GitHub-release metadata (because Zenodo's GitHub
  integration accepts a scalar license field, this sets `MIT` for the software
  record while documenting the paper/data/artifact CC-BY-4.0 terms in the
  description notes; `CITATION.cff` retains the full dual-license array).
- `LICENSE`: public copyright holder, MIT for software, CC-BY-4.0 for paper,
  documentation, generated data, results, and artifacts with legal-code pointer,
  explicit MathDial upstream CC BY 4.0 attribution, and MRBench taxonomy notice.
- `DATA_PROVENANCE.md`: current paths, MathDial source/license/changes and
  attribution, MRBench taxonomy attribution, v1/v2/v3 relationship, hosted-model
  non-determinism, v3 re-judge provenance, synthetic simulation caveat, and
  no-human-subjects statement.
- `codemeta.json`: valid CodeMeta JSON with public identity, mixed licenses,
  Python 3.11+ runtime, archive version `3.1.0`, honest `creativeWorkStatus`
  (submission canceled; venue not yet decided), repository URL, and no
  placeholders or fabricated identifiers.
- `README.md`: public identity/status, no stale README result numbers, v2
  corrected results/tables with missing-label disclosure and sensitivity,
  latency/equity transparency, M4/M5 architecture and usage examples, governance
  guidance, provenance/licensing links, and notice that internal
  audit/prompt/draft files are excluded from public archives.
- At the time of the M5 record, frozen `benchmarks/v1/`, `legacy/`, and
  `paper/` were not modified (see the publication maintenance addendum below).

---

## Publication maintenance addendum (2026-12-27)

The publication copy is a separate reviewed snapshot; the original project
files remain untouched. In that snapshot: `poetry.lock` was removed for a
pip/setuptools-only release; superseded version-specific Zenodo DOI claims were
removed from metadata pending a new DOI for the reviewed release; and the
placeholder prework-video URL in `legacy/vr_chatroom/static/index.html` was
replaced, with `legacy/SHA256SUMS` and `legacy/README.md` updated to document
the versioned change. The manuscript's scientific wording and compiled PDF were
also revised during review. The reviewed release is tagged `v3.1.0` and
uses archive version `3.1.0` in the CFF and CodeMeta metadata.

---

## 5. Verification

- `python -m compileall -q src tests` passed.
- Full real `pytest` suite via `.venv/bin/pytest -q`: **133 passed, 0 failed** (including v3 re-judge tests).

## Publication format update (2026-12-25)

The manuscript now uses the standard LaTeX `article` class with natbib and
`plainnat`, and no longer targets a named journal. The Springer class, layout,
and bibliography files were removed; their redistribution caveat no longer
applies. The current release metadata and PDF are maintained at the repository
root and under `paper/`.
- Added M5 tests: `tests/unit/test_governance.py`,
  `tests/integration/test_webxr_m5.py`, and
  `tests/unit/test_release_reconciliation.py`.
- Frozen baseline manifests for `benchmarks/v1/` and `legacy/` pass unchanged;
  `benchmarks/v2/SHA256SUMS` and `benchmarks/v3/SHA256SUMS` verify; baseline archive checksum remains valid. v3 re-judge disclosure is documented in `README.md`, `DATA_PROVENANCE.md`, `docs/m4/IMPLEMENTATION.md`, and `benchmarks/v3/rejudge/PROVENANCE.md`.
