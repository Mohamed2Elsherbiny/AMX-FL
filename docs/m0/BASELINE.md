# M0 Baseline Preservation Record

**Date:** 2026-12-15  
**Decision:** Preserve the original repository state as an immutable SHA-256 archive before any framework edits.

## Immutable archive

- Archive: `/home/melsherbiny/projects/VRChat-main-baseline-2026-12-15.tar.gz`
- Checksum file: `/home/melsherbiny/projects/VRChat-main-baseline-2026-12-15.tar.gz.sha256`
- SHA-256: `359ab6043e552aaf5d8bb43669d42ab400273c5f776658839d80cb280e69b4ad`
- Archive excludes `.git`, `__pycache__`, `*.pyc`, and `.env`; contains no secrets.
- Archive was created from the repository state including this M0 audit/spec document, before freezing/moving legacy files.

Verification command:

```bash
sha256sum -c /home/melsherbiny/projects/VRChat-main-baseline-2026-12-15.tar.gz.sha256
```

## Frozen repository layout decisions

1. Original scripts/data/results were frozen without content changes:
   - `benchmarks/v1/` — datasets, raw benchmark responses, results JSON, artifacts, `README.md`, `SHA256SUMS`.
   - `legacy/` — original benchmark scripts, VR chatroom PoC, legacy `requirements.txt`, `README.md`, `SHA256SUMS`.
2. Equity/statistics fixes are deferred to versioned M4 evaluation work. v1 results are preserved and must not be overwritten.
3. `amxfl` framework development proceeds under `src/amxfl/` (M1 onward).
