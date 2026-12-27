# Legacy reference implementation (2026-12-15; publication fix 2026-12-27)

This directory preserves the original RAR scripts and VR chatroom PoC for
audit/reference. It is not imported by the `amxfl` framework and must not be
treated as a target architecture.

## Layout

- `scripts/` — original benchmark, statistics, equity stress-test, latency, and sample-preparation scripts.
- `vr_chatroom/` — original FastAPI/WebSocket/A-Frame PoC with `RAIOSAgent` base, RAR moderator, XR tutor, evaluator, kernel, and static frontend.
- `requirements.txt` — original dependency list for the legacy `code/` layout.
- `SHA256SUMS` — checksums of frozen files relative to this directory.

## Publication maintenance change (2026-12-27)

The 2026-12-15 snapshot was preserved byte-for-byte until publication review.
One placeholder prework-video URL in `vr_chatroom/static/index.html` was
replaced with a neutral instruction to use the instructor-provided video link,
and the corresponding SHA-256 entry in `SHA256SUMS` was updated. No other legacy
file was changed by this maintenance edit.

## Status

Frozen historical code. Known defects and architectural divergence are
documented in `docs/m0/M0_REPOSITORY_AUDIT_AND_M1_M2_SPEC.md`. Path assumptions
inside these scripts refer to the original repository layout (see the archived
baseline snapshot referenced in `docs/m0/BASELINE.md`); they are not guaranteed
to run from this layout. New implementation belongs under `src/amxfl/`.
