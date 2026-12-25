# Publication / DOI / Patent-Readiness Audit

**Repository:** `/home/melsherbiny/projects/VRChat-main`
**Audit date:** 2026-12-15
**Scope:** Execute `PUBLICATION_RELEASE_PROMPT.md` without performing any external publication, push, tag, DOI minting, email, or filing.
**Status:** Audit and drafts updated with author decisions (see §9). **Release is BLOCKED only on scientific/engineering fixes and final archival packaging** — anonymity and patent-clearance blockers are resolved. No external actions taken.

## Author decision update (2026-12-15)

- Journal submission attempt was **canceled**; project continues as independent development/extension. No double-blind review constraint currently applies.
- **No patent filing** has been made, and the author selects **defensive publication / open release only** (no patent filing intended).
- API key will be supplied on request for live judge/benchmark calls.
- Declared vs anonymous identity placement can be finalized later; author is **not affiliated with AASTMT** — project was independently ideated and implemented.
- The `anonymous.4open.science` link is **not working**, so it is not a live public disclosure.

## Assumptions

1. No journal review is active (submission canceled); public identity is the default and no anonymous-review build is required unless the author later submits elsewhere.
2. The author has chosen defensive publication / open release only and does not intend to file a patent now. This intentionally creates public prior art; legal/patent notes are retained as risk flags only, not legal advice.
3. `data/mathdial_test.csv` is the upstream MathDial test split. Upstream GitHub README (`eth-nlped/mathdial`) states CC BY 4.0; that license requires attribution and license notice.
4. The hosted Groq API was not called during this audit (key to be provided when needed); live-API behavior and model availability were verified by code inspection only.
5. NumPy/SciPy were unavailable in the audit shell, so `compute_stats.py` was not executed; its logic and outputs were inspected, and simple counts/means were recomputed with the standard library.
6. Source files have not been edited yet; this audit produces concrete edits and separate draft files. The prompt and audit files are internal working documents and should be excluded from the public archive unless intentionally moved to `docs/`.

---

# 1. Repository audit report

## 1.1 File inventory

| Path | Role | Intended license / status | Audit notes |
|---|---|---|---|
| `README.md` | Reproduction guide, results summary | Repo docs (assumed CC-BY-4.0 / MIT) | Contains stale numbers and wrong n=41 record count; also includes "Anonymized for review" claim contradicted by manuscript. |
| `LICENSE` | Dual MIT (code) / CC-BY-4.0 (paper, data, artifacts) + third-party notes | MIT + CC-BY-4.0 | Copyright line still says "anonymized for review"; scope of CC-BY section ambiguous for `data/benchmark_responses.json` and `data/mrbench_sample.json`; no full CC-BY text (link only); no MathDial attribution URL/version. |
| `CITATION.cff` | CFF 1.2.0 metadata | MIT declared | Valid YAML (checked), but author is placeholder "Anonymized for review"; missing `version`, `date-released`, `repository-code`, `doi`, `url`, `keywords` ok; single `license: MIT` misrepresents mixed licensing; preferred-citation points to "under review". |
| `requirements.txt` | Root Python deps | — | Unpinned lower bounds (`>=`); mixes pipeline and chatroom extras; no lockfile/hashes. |
| `paper/manuscript.tex` | Springer `svjour3` manuscript | CC-BY-4.0 intended | **Identity leak:** author name/affiliation/email/ORCID at lines 47–55; also rendered in PDF. Stale comment line 1 says "IEEE TLT submission". Data Availability cites anonymous.4open.science + future Zenodo DOI. Claims persistent kernel and 3-judge consensus not fully supported by code/data. |
| `paper/manuscript.pdf` | Compiled PDF, 17 pp. | CC-BY-4.0 intended | PDF metadata Author field is blank, **but page 1/body contains name, affiliation, email, ORCID** (verified with `pdftotext`). Created 2026-09-10. |
| `paper/references.bib` | Bibliography | — | MathDial and MRBench entries present; MathDial entry lacks DOI/URL/license note (may be optional). |
| `paper/svjour3.cls`, `spbasic.bst`, `svglov3.clo` | Springer template files | Third-party, Springer terms | Redistributed in repo; confirm Springer template redistribution terms before public repo. LICENSE notes them but no source/version. |
| `code/vr_chatroom/server.py` | FastAPI + WebSocket + static WebXR chatroom | MIT | Loads `kernel_state`; no auth (local PoC); starts RAR/evaluator on each chat turn. |
| `code/vr_chatroom/kernel.py` | In-memory kernel dicts + YAML loader | MIT | **Loads** YAML but has **no save/write path**; decisions are lost on restart. Paper line 485 says "persistent research kernel" — inaccurate. |
| `code/vr_chatroom/agents/rar_moderator.py` | Reference RAR agent | MIT | Simplified implementation: `_plan` heuristics (including `len(transcript.split("User")) > 6`, which does not match chat speaker names), `_reflect` hardcoded scores, only Reason calls LLM. **Not the same RAR loop as `run_benchmark.py::rar_tutor`** (4 live LLM stages). Default model `qwen/qwen3.8-27b`. |
| `code/vr_chatroom/agents/evaluator.py` | 5-criteria evaluator + token-weighted entropy | MIT | Entropy metric implemented; fallback canned scores when no key/API error. |
| `code/vr_chatroom/agents/vr_tutor.py` | Renders intervention as avatar message | MIT | Text-to-speech is in `static/index.html` (`speechSynthesis`), not in this module. |
| `code/vr_chatroom/agents/base_agent.py`, `__init__.py`, `requirements.txt` | Agent base + unpinned deps | MIT | Unpinned deps. |
| `code/vr_chatroom/static/index.html` | A-Frame/WebXR frontend + TTS | MIT | Local dev chat UI. |
| `code/scripts/_repo_paths.py` | Repo path resolver | MIT | Works from any cwd after install. |
| `code/scripts/prepare_benchmark.py` | Builds `data/mrbench_sample.json` from MathDial test CSV | MIT | Downloads MathDial if missing; uses MathDial `qid` as instance identifier. **MathDial `qid` identifies the problem, not the dialogue row** (multiple rows per qid across scenarios), so 100 sampled rows contain only 88 unique qids. |
| `code/scripts/run_benchmark.py` | Live RAR + baseline + 3 judges, writes responses + artifact 14 | MIT | Resume checkpoint keyed by `qid` (collides for repeated problem IDs) and `done_qids` is not updated inside the loop; uninterrupted vs resumed runs can differ. Stale generated artifact 14. |
| `code/scripts/compute_stats.py` | DAMR, Wilson CIs, McNemar, Cohen κ, Krippendorff α → stats JSON + artifact 15 | MIT | Docstring says n=41 and wrong output path (actual `data/results/stats_summary.json`). Consensus labels computed upstream; missing judge labels handled inconsistently (see §1.3). |
| `code/scripts/multiparty_stress_test.py` | Synthetic 4-party equity stress-test → results + artifact 16 | MIT | Deterministic seeds; matches paper/artifact. Imports evaluator via `sys.path`. |
| `code/scripts/latency_from_records.py` | Recover clean latency from recorded run → results + artifact 17 | MIT | Docstring says n=41 and stale output path; threshold 3000 ms keeps only 5/42 records; manuscript does not state n=5 post-hoc filter/threshold clearly. |
| `code/scripts/latency_profile.py` | Live latency profiling script | MIT | Duplicate/competing method with threshold 8000 ms, writes same outputs; not listed in README. |
| `data/mathdial_test.csv` | MathDial test split | Upstream **CC BY 4.0** (confirmed via upstream README) | 599 data rows, 394 unique problem IDs (problem-level qid by design). Redistribution OK with attribution/license, but repo lacks explicit provenance header/URL/version. |
| `data/mrbench_sample.json` | Deterministic sample of 100 MathDial-converted instances | CC-BY-4.0 (generated from MathDial; derivative must keep attribution) | 100 entries, **88 unique qids**; duplicates are distinct dialogues/scenarios sharing a problem ID, not byte-identical rows. |
| `data/benchmark_responses.json` | Raw RAR/baseline responses + per-judge labels + latency | CC-BY-4.0 intended | **42 records, 41 unique qids** (two distinct dialogues share qid 6000063, indices 33–34). Two baseline records have missing judge labels (indices 24 and 41). |
| `data/results/stats_summary.json` | Computed stats (n=42) | CC-BY-4.0 intended | Matches manuscript tables and artifact 15 (computed on all 42 records). |
| `data/results/multiparty_results.json` | Equity results | CC-BY-4.0 intended | Matches artifact 16 and manuscript. |
| `data/results/latency_results.json` | Clean latency, n_clean=5 | CC-BY-4.0 intended | Matches artifact 17 and manuscript table means. |
| `artifacts/14-benchmark-results.md` | Benchmark report | CC-BY-4.0 intended | **Stale**: says sample size 2, RAR 100 / baseline 87.5; contradicts README and manuscript (42 records). |
| `artifacts/15-statistics.md` | Statistics report (n=42) | CC-BY-4.0 intended | Matches stats JSON and manuscript. |
| `artifacts/16-multiparty-equity.md` | Equity report | CC-BY-4.0 intended | Matches JSON and manuscript. |
| `artifacts/17-latency.md` | Latency report | CC-BY-4.0 intended | Matches JSON; states 5 retained runs. |
| `.gitignore` | Ignores LaTeX artifacts, pycache, .env, kernel state, OS files | — | Good; add `.pytest_cache/`, `.DS_Store` present, possibly `paper/*.pdf`? decide; `.env` excluded. |
| `PUBLICATION_RELEASE_PROMPT.md` | User-requested prompt file | Not yet licensed/documented | Created this session; contains local filesystem path; remove or move outside public archive. |
| `PUBLICATION_RELEASE_AUDIT.md` | This audit | Not yet licensed | Created this session; do not include in anonymous/public archive unless intended. |
| `release_drafts/` | Draft config/metadata files from this audit | Draft | Not yet applied; review before copying into repo. |

## 1.2 Secrets, PII, paths, binaries

- **No API keys or `.env` files found.** Code reads `GROQ_API_KEY` from environment; README shows placeholder only. `.gitignore` excludes `.env` and `code/vr_chatroom/kernel_state/`.
- **No personal data beyond public MathDial dialogue text.** MathDial is a public research dataset; no human-subject identifiers observed in sampled rows. Still verify upstream license/terms for redistribution (CC BY 4.0 with attribution).
- **Identity leak (critical for double-blind):** `paper/manuscript.tex` lines 47–55 and the compiled PDF body contain author name (`Mohamed Ibrahim Abdelaziz`), affiliation (`AASTMT, Alexandria, Egypt`), email (`melsherbiny0924@gmail.com`), and ORCID (`0009-0008-9652-2159`). README line 15, LICENSE line 1, and CITATION say anonymized. The anonymous review copy must be rebuilt from a sanitized `.tex` and all metadata/artifacts checked.
- **No git repository exists** (`git status` → not a repo). If initialized later for anonymous review, use an anonymous git identity/email, because commit author metadata would otherwise leak identity.
- **Local absolute path** only appears in the new prompt file (`/home/melsherbiny/projects/VRChat-main`); remove before any public archive.
- **Large files:** `data/mathdial_test.csv` 1.71 MB, `paper/manuscript.pdf` 379 KB, `benchmark_responses.json` 168 KB, `mrbench_sample.json` 168 KB — all modest.
- **Python caches:** `__pycache__` generated during audit was removed.

## 1.3 Numerical reconciliation (facts found)

### A. Sample size / item identity

- `data/benchmark_responses.json` has **42 records**; **41 unique `qid` values**. Records 33 and 34 both have `qid=6000063` but are **two different dialogues/scenarios** for the same MathDial problem (different history/reference/response), verified from `data/mrbench_sample.json`.
- `data/mrbench_sample.json` has **100 records / 88 unique qids**. This is expected from MathDial's schema (`qid` = problem id; `scenario` = session order), not duplicate file corruption. However `prepare_benchmark.py` and `run_benchmark.py` treat `qid` as the unique instance key.
- Consequence 1: README's "exactly these records n=41" and "n=41" label are wrong as a record count; the 42 records include 41 distinct problems. `stats_summary.json`, manuscript abstract/tables, and artifacts 15/17 use **n=42** (record-level).
- Consequence 2: statistical independence is slightly compromised because two records share the same problem (likely correlated); manuscript says "n=42 dialogues" without noting this. Sensitivity analysis excluding the second record (keeping first, 41 records) changes means from **78.0/96.1 → 78.0/96.6**, baseline not-revealing from 9.5% → 7.3%, guidance 83.3% → 82.9%, actionability 85.7% → 85.4%. The headline conclusion (RAR withholds 100%) is unchanged.
- Consequence 3: `run_benchmark.py` resume skips by `qid` and does not update the done-set inside the run loop. Fresh full run vs resumed run can differ for repeated qids; README's resume promise is not deterministic.

### B. Missing judge labels vs "three-judge consensus"

- Record index 24 (`qid 5000928`, baseline): `openai/gpt-oss-20b` labels are all empty; consensus falls back to 2 judges (tie-break for tone used primary judge: `neutral` vs other judge's `encouraging`).
- Record index 41 (`qid 5000985`, baseline): both `gpt-oss-20b` and `gpt-oss-120b` labels are all empty; consensus equals the single `qwen3.8-27b` judge, despite paper/README stating "three-judge consensus"/"majority vote of three judges".
- `compute_stats.py::cohen_kappa` was called for IRR with `""` appended for missing labels, which treats missing as a valid category (and can distort pairwise κ). Krippendorff α converts empty to `None`. Affected n is small (2 baseline responses; 24 judge-dimension cells empty out of 42×2×8×3 = 2016 judge cells ≈ 1.2%), but it must be disclosed or repaired before publication.
- `stats_summary.json` and artifact 15 report mean pairwise κ = 0.603, Krippendorff α = 0.920; manuscript says 0.60/0.92 (consistent). README says mean κ = 0.49 (stale/inconsistent).

### C. Stale/inconsistent reported results

| Metric | README.md (lines 123–134) | `stats_summary.json` / manuscript / artifact 15 | Verdict |
|---|---:|---:|---|
| Sample n | 41 | 42 (41 unique problem ids) | README wrong label/count; DATA has 42 records |
| Not revealing baseline→RAR | 9.8% → 100%, p<0.001 | 9.5% → 100%, p≈7.3e-12 | README stale |
| Providing guidance | 85.4% → 100%, p=0.031 | 83.3% → 100%, p=0.016 | README stale |
| Actionability | 87.8% → 100%, p=0.063 | 85.7% → 100%, p=0.031 | README stale |
| Mean DAMR | 79.6% → 96.0% | 78.0% → 96.1% | README stale |
| Mean pairwise Cohen κ | 0.49 | 0.603 | README stale |
| Krippendorff α | 0.92 | 0.920 | consistent |
| Equity H_norm | 0.669 → 0.754 (+0.085), 50 groups | same | consistent |
| Latency total | ~3.97 s (three sequential calls) | 3970 ms over 5 clean runs | README doesn't mention n=5; otherwise consistent |

- `artifacts/14-benchmark-results.md` is from an earlier **n=2** run (RAR 100%, baseline 87.5%) and does not match the current 42-record data. It is the output target of `run_benchmark.py`, so it must be regenerated (or removed and regenerated) from final records.
- `compute_stats.py` docstring says n=41 and outputs `data/stats_summary.json` (actual: `data/results/stats_summary.json`). `latency_from_records.py` docstring says n=41 and output `data/latency_results.json` (actual: `data/results/latency_results.json`).
- `paper/manuscript.tex` comment line 1 says "IEEE Transactions on Learning Technologies (TLT) submission" while lines 3–5 and `\journalname` target ETR&D.
- `README.md` says generator `openai/gpt-oss-120b` for evaluation (true in `run_benchmark.py`), while the interactive `code/vr_chatroom/agents/*.py` default model is `qwen/qwen3.8-27b` (not necessarily wrong, but should be clarified as separate PoC default).

### D. Code/claim mismatches

- **RAR implementation split:** benchmark uses `run_benchmark.py::rar_tutor` (PLAN, RETRIEVE, REASON, REFLECT with 4 sequential LLM calls for plan/reason/reflect and local retrieve). The "reference implementation" `code/vr_chatroom/agents/rar_moderator.py` uses heuristic plan (`_plan`), local retrieve, one LLM reason call, and **heuristic `_reflect` scores** (no LLM reflection). The repository therefore does not contain one shared RAR implementation; a reader cannot reproduce the benchmark RAR from the package's `agents/` module. Also `_plan` checks `transcript.split("User")` while server chat names are arbitrary (`Alice`, etc.), so `balance_participation` may never trigger in the PoC.
- **Kernel persistence:** paper line 485 says "All decisions and artifacts are committed to a persistent research kernel"; `kernel.py` has `_load_all()` but **no save method**, so decisions live only in memory and are never written to `kernel_state/*.yaml`.
- **Latency filtering:** `latency_from_records.py` keeps only records whose plan/reason/reflect are each ≤3000 ms → `n_clean=5` of 42. This selection criterion is post hoc and should be justified/described in manuscript (currently manuscript says "over clean un-throttled runs" without n=5/threshold). `latency_profile.py` uses a different threshold (8000 ms) and is redundant/unmentioned in README.
- **Test coverage/engineering:** no tests, CI, lockfile, `pyproject.toml`/packaging, `Makefile`, `.env.example`, checksum manifest, `codemeta.json`, or git repo. `py_compile` passes for all Python files; JSON files parse; `CITATION.cff` parses as YAML.

### E. Data provenance / licensing

- Upstream MathDial GitHub README states **CC BY 4.0** (`eth-nlped/mathdial`), with attribution required. `data/mathdial_test.csv` is redistributed without a local NOTICE/provenance header; README mentions Macina et al. (2023) and "original license" but not the URL/version/license identifier. Add attribution and note that derived `mrbench_sample.json` contains derivative content from MathDial.
- `LICENSE` section 2 says CC-BY-4.0 covers `paper/`, `data/results/`, `artifacts/`, "generated responses and derived statistics"; unclear whether it covers `data/mathdial_test.csv` (third-party, must stay under CC BY 4.0 with attribution), `data/mrbench_sample.json` (derived from MathDial), and `data/benchmark_responses.json` (generated + prompts involve model outputs; clarify). Include full CC-BY-4.0 text or a clear pointer + copy; keep third-party notices.
- Springer class/style files are third-party; confirm redistribution terms. `LICENSE` already disclaims them, but add source/version and don't imply MIT/CC-BY ownership.
- `LICENSE` copyright line "The Authors (anonymized for review)" must become the real copyright holder (public release), and README line 15/CITATION author must match the public configuration.

---

# 2. Critical contradictions table

| # | Issue | Locations | Recommended resolution | Owner decision needed |
|---|---|---|---|---|
| C1 | **Resolved:** double-blind conflict no longer applies; manuscript still lists incorrect AASTMT affiliation | `paper/manuscript.tex:47–55`, PDF p.1; `README.md:15`; `LICENSE:1`; `CITATION.cff:7,30` | Use public identity (declared author), change affiliation to **Independent Researcher** (remove AASTMT), update README/LICENSE/CITATION accordingly; optional anonymous draft retained only for future submissions | Author confirms public name/email/ORCID and independent affiliation wording |
| C2 | Sample-size/identity confusion: 42 records vs 41 unique qids; README says n=41 records; artifact 14 says n=2 | `README.md:44,104–107,123`; `data/benchmark_responses.json`; `data/mrbench_sample.json`; `artifacts/14-benchmark-results.md:6,42,48`; docstrings | Decide analysis unit: (a) keep 42 dialogue rows, disclose 41 problems with one repeated problem and correlation caveat; or (b) dedupe to one dialogue per problem (or resample unique problems), rerun/recompute. Fix sample key to `instance_id` (qid+scenario+row hash). Regenerate artifact 14 and README | Choose (a), (b), or paid full rerun |
| C3 | README key numbers do not match data/manuscript | `README.md:123–134` vs `data/results/stats_summary.json` and manuscript | Replace README table with values from authoritative `stats_summary.json` (or recomputed final analysis) and add timestamp/version note | Confirm final analysis after C2 |
| C4 | "Three-judge consensus" claim vs 2 records with missing judge labels | `data/benchmark_responses.json` indices 24, 41; `paper/manuscript.tex:533–539,576–585`; `compute_stats.py` κ handling | Re-run missing judge labels if possible; else exclude the 2 baseline records or report available-judge fallback + sensitivity; fix κ computation to ignore missing rather than treating `""` as label; disclose exact judge counts | Choose re-judge vs exclusion vs fallback disclosure |
| C5 | Benchmark RAR and reference implementation are different algorithms; kernel not persistent | `code/scripts/run_benchmark.py` vs `code/vr_chatroom/agents/rar_moderator.py`; `kernel.py`; `paper/manuscript.tex:485` | Refactor shared RAR module used by both (or document difference explicitly and align paper claims); add YAML save in kernel or soften "persistent" to "in-memory with load support" | Decide scope: code fix vs paper wording |
| C6 | Stale artifact 14 (n=2) contradicts final 42-record results | `artifacts/14-benchmark-results.md` | Regenerate artifact 14 from `benchmark_responses.json` without new API calls (rewrite `write_results` invocation) or rerun final pipeline | Confirm which record set is final |
| C7 | Journal comment mismatch: "IEEE TLT submission" vs ETR&D | `paper/manuscript.tex:1` vs lines 3–5, 31 | Delete/update line 1 comment; ensure template/format matches ETR&D | Confirm target journal/status |
| C8 | **Resolved:** Data Availability still cites dead anonymous.4open.science link + future Zenodo DOI | `paper/manuscript.tex:809–815`; `README.md:15–16` | Remove dead anonymous link; after fixes and DOI minting, cite real public repository URL + Zenodo concept/version DOI and MathDial source/license; fix README immediately | Confirm final repo URL and whether to mint DOI now or after code/scientific fixes (recommended after fixes) |
| C9 | Licensing metadata incomplete/inconsistent: mixed licenses vs CFF `license: MIT`; MathDial provenance missing; anonymized copyright | `LICENSE`; `CITATION.cff:23`; `README.md:138–144`; `data/mathdial_test.csv` | Add provenance/NOTICE for MathDial (CC BY 4.0, URL, attribution), clarify file/directory coverage, include CC-BY text/pointer, update copyright to real public holder, note mixed license in CFF/Zenodo | Confirm license choices and employer/IP policy |
| C10 | Engineering hardening missing: unpinned deps, no lockfile/tests/CI/.env.example/manifest/codemeta/git | Repo root | Apply drafts in `release_drafts/`; add smoke tests, `requirements.lock`, SHA256 manifest, optional CI; initialize git with public identity (Independent Researcher) if review repo needed | Author accepts added files |
| C11 | Latency profile selection (n=5, threshold 3 s) and duplicate `latency_profile.py` (8 s threshold) | `latency_from_records.py`; `latency_profile.py`; `artifacts/17-latency.md`; manuscript Table latency | Document n=5 and selection rule in manuscript/README; consolidate/deprecate one script; fix stale docstrings | Confirm acceptable or recollect larger clean latency sample |
| C12 | Model/dependency reproducibility: hosted Groq models may change/deprecate; no temperature/seed/prompt version archive beyond code | `run_benchmark.py`; `rar_moderator.py`; README | Archive exact prompts/model IDs/date/API responses (already have outputs), record model snapshot dates, note non-determinism/API drift in Limitations/README | Confirm model/API records to archive |
| C13 | Manuscript claim "persistent" and "text-to-speech in VR" nuance | `paper/manuscript.tex:479–486`; frontend has browser `speechSynthesis` | Verify wording matches actual PoC (browser TTS, in-memory kernel) | Author approves wording |
| C14 | Prompt/audit files added at repo root contain local absolute path and internal strategy | `PUBLICATION_RELEASE_PROMPT.md`, `PUBLICATION_RELEASE_AUDIT.md` | Exclude from public archive or move outside before git commit; do not include in anonymous review artifact | Author decides keep/remove |

---

# 3. Release-readiness checklist

| Item | Status | Action |
|---|---|---|
| Remove identity from review manuscript/PDF | **BLOCKED** | Create anonymized `.tex`/PDF; rebuild; verify `pdftotext`/metadata clean |
| Resolve n=42 vs n=41 and repeated problem IDs | **BLOCKED** | Author decision; fix `instance_id` keying; recompute/regenerate |
| Missing judge labels / IRR sensitivity | **BLOCKED** | Re-judge or exclude/disclose; fix missing handling in `compute_stats.py`; recompute stats |
| Regenerate stale artifact 14 | **BLOCKED** | Rewrite from final records or rerun |
| Align README numbers/results with final analysis | **BLOCKED** | Edit README table; remove stale claims |
| Fix journal comment mismatch | Ready | Simple edit in `manuscript.tex` |
| Document RAR implementation parity / kernel persistence | **BLOCKED** | Code refactor or manuscript correction |
| Provenance & license clarity (MathDial CC BY 4.0, Springer, mixed license) | **NEEDS DECISION** | Add `DATA_PROVENANCE.md`/NOTICE, update LICENSE, CFF |
| Dependencies pinned / `.env.example` / lockfile | **BLOCKED** | Apply drafts, generate lock with `pip-compile`/`pip freeze` in clean venv |
| Tests / smoke checks / CI | **NEEDS WORK** | Add basic tests (path resolution, stats on fixture, entropy metric, JSON schema); optional GitHub Actions |
| Checksums / manifest / codemeta / CFF validation | **NEEDS WORK** | Add `SHA256SUMS`, `codemeta.json`; validate CFF with `cffconvert` if available |
| Git repo initialization | **READY** | `git init`; use public author identity (Independent Researcher); exclude drafts/audit/internal prompt from public repo |
| IP / patent gate documented | **BLOCKED** | Author + IP counsel decide sequence before any public upload/DOI |
| DOI deposit / archival snapshot | **BLOCKED** | Mint after scientific/engineering fixes; defensive open release is author-approved (§6) |
| Post-DOI metadata backfill (README/CFF/manuscript Data Availability) | **NOT STARTED** | After DOI minted |
| Research follow-up plan (VR study, software paper, invention disclosure) | **DRAFTED** | See §7 |

---

# 4. IP / disclosure decision brief

## 4.1 Disclosure status (facts vs risks)

**Already public (third-party):** MathDial dataset and MRBench taxonomy/paper are public prior art (not owned by this project). Their presence constrains any patent claim that merely combines them generically.

**Anonymous link status:** Author confirms `https://anonymous.4open.science/r/amx-fl-rar` is **not working**. It is therefore not treated as a live public disclosure; still remove the dead link from the manuscript. If the author later learns it was accessible publicly, record the date for completeness (relevant only as a defensive-publication date, since no patent filing is planned).

**Not yet public (assuming no other uploads/preprints/talks):**
- manuscript PDF/TeX with author identity (local only);
- benchmark outputs, prompts, code, derived stats in this repository (local only);
- RAR composition details, token-weighted equity trigger, kernel design (unless disclosed elsewhere, e.g., thesis, conference talk, social post, preprint).

**No git history exists**, so no public commits yet; but the reviewer-facing repo may already expose content if posted.

## 4.2 Decision matrix

| Strategy | What happens | Patent effect (general) | Research/open-science effect | When to choose |
|---|---|---|---|---|
| **A. Patent-first, then publish/open** | Keep repo/manuscript private/non-public; prepare and file provisional (US) and/or priority application/PCT via counsel **before** public DOI/repo/preprint; then release code/paper with DOI after filing | Preserves priority date for novel subject matter (assuming patentable); public disclosure after filing generally safe for own filing, but verify counsel | Delayed public release; journal double-blind may still work with anonymous PDF but public code must wait | Author/institution wants patent protection and owns rights |
| **B. Defensive publication / open release only** | Publish paper + code + DOI immediately; use open license (MIT/CC-BY) | Public disclosure becomes prior art against others; forfeits own patent rights in absolute-novelty jurisdictions (e.g., EPO/CN generally no grace; US has limited 1-year inventor grace but don't rely without counsel) | Maximum reproducibility/citation/impact; aligns with journal data policy | No patent intent, or institution prefers open science |
| **C. Hybrid: file provisional, then open release quickly** | File provisional first (relatively low cost, 12-month priority), release DOI/paper after filing or after journal acceptance; decide non-provisional/PCT within 12 months | Preserves priority while allowing publication soon; requires ownership/inventorship clarity and budget for conversion | Good balance: early citation + optional patent | Likely recommended if patent interest is genuine but uncertain |
| **D. Embargoed archive / private DOI** | Create private/embargoed Zenodo deposit (reserve DOI if feature available) for reviewers/institution; public release after acceptance/filing | Avoids public disclosure until release; private archive is not prior art | Restricts sharing; journal/readers need access plan | Needed during review if anonymous link insufficient |

## 4.3 Sequence recommendation (hold points)

**Selected strategy: B — Defensive publication / open release only (author-confirmed 2026-12-15).** No patent filing is intended; public release with DOI intentionally establishes prior art and timestamp. Strategies A/C/D below are not selected and retained for context only. Sequence:

1. **DECISION 1 — Record defensive-publication choice (done):** No patent filing; no anonymity requirement; independent author (not AASTMT). The dead anonymous link is not a disclosure.
2. **DECISION 2 — Scientific consistency fixes (current gate):** Resolve n=41/42 and analysis unit, missing judge labels/IRR handling, artifact 14, README numbers, benchmark-vs-PoC RAR parity, kernel persistence claim, latency n=5 disclosure.
3. **DECISION 3 — Metadata/licensing/engineering fixes:** Public identity with Independent Researcher affiliation; remove AASTMT; fix LICENSE/CFF/README; add MathDial provenance; pin deps/tests/manifest; clean repo.
4. **DECISION 4 — Public release & DOI:** Create public repo (real identity, independent), archive snapshot on Zenodo/other, mint DOI, link DOI in README/CITATION/manuscript Data Availability, rebuild PDF.
5. **DECISION 5 — Post-release research roadmap:** Controlled VR study preregistration, full/clean evaluation rerun if desired, software paper/artifact badge, follow-up publications; defensive publication is now on record.

## 4.4 License compatibility notes

- **MIT:** permissive; no express patent grant (unlike Apache-2.0, which includes an express patent license). Public release under MIT still creates prior art and doesn't stop others practicing; it does not itself assign patents.
- **CC-BY-4.0:** copyright license for paper/data; does **not** grant patent rights (CC licenses explicitly exclude patent/ trademark rights). Suitable for paper/data once public; attribution required; MathDial derivative must retain attribution.
- **If patenting is planned:** do not add an express patent grant (avoid Apache-2.0 unless counsel approves); keep MIT/CC-BY or custom terms consistent with institutional policy; ensure contributor/institution ownership is documented (CLA/assignment if multiple authors later).
- **Trade secrets:** none evident beyond unpublished methods/data; once published cannot be reclaimed.

## 4.5 Potentially novel elements for disclosure review (not a patentability assertion)

Flag these to counsel/prior-art search; do not claim they are patentable:
1. Four-stage **Plan–Retrieve–Reason–Reflect** moderation loop specialized to real-time pedagogical constraints (latency, pedagogical validity, participation equity), including reflect-before-utterance self-critique.
2. **Token-weighted normalized Shannon entropy** participation-equity metric and closed-loop trigger that identifies lowest-token contributor and directs an invitation, then re-measures.
3. **Kernel-backed multi-agent architecture** (RAR moderator + XR tutor + evaluator with decision/artifact logs) embodied in WebXR chatroom; RAIOS decision/rationale logging schema.
4. **Evaluation protocol** combining MRBench/MathDial unit test with three-LLM-judge consensus/DAMR + synthetic multi-party stress-test (more likely publishable method than patentable).
5. Specific prompt/architecture variants and latency mitigations (stage fusion, small/quantized planner, speculative pre-drafting) if actually reduced to practice later.

## 4.6 IP counsel questions (not needed under selected strategy B)

The author selected defensive publication / open release only and made no patent filing. Under this choice, no provisional/PCT filing is planned and public release intentionally creates prior art. Retain this note only if the author later reconsiders patent protection: the public release date/DOI becomes the disclosure date; independent authorship (no AASTMT affiliation) means no institutional employer policy is implicated based on the author's statement, but confirm no third-party agreements exist.

# 5. Concrete edit plan and draft files

No source files were modified and no commands below were executed. Draft files are in `release_drafts/` (safe to copy after review).

## 5.1 `paper/manuscript.tex` (and rebuilt PDF)

| Location | Change | Phase |
|---|---|---|
| Line 1 comment | Replace `%% IEEE Transactions on Learning Technologies (TLT) submission` with accurate target/working-paper note or remove | Now |
| Lines 47–55 author block | Change affiliation from AASTMT to **Independent Researcher** (author states no AASTMT affiliation); keep name `Mohamed Ibrahim Abdelaziz`, email, ORCID if author confirms; optionally set PDF metadata author | Public release |
| Line 31 `\journalname` | Update if targeting another venue; ETR&D submission was canceled, so mark target venue TBD/working paper | Now |
| Lines 79, 157, 292, 510, 546, 593, 659, 761 and Table 1 | If keeping 42 records from 41 unique problems: phrase "42 dialogue instances from 41 unique MathDial problem IDs (one problem appears in two scenarios)" and add correlation caveat; if dedupe, update all n and stats | After decision |
| Lines 533–539, 576–585, 645–655 | Disclose missing judge labels/fallback (or re-judge with provided API key); clarify IRR handling; state clean-latency n=5/3 s threshold in Table latency caption/text if retained | After fix |
| Lines 479–486 | Match wording to implementation: browser SpeechSynthesis TTS; kernel persistence is in-memory unless `kernel.py` save is added; clarify benchmark RAR vs PoC RAR parity | After code/paper decision |
| Lines 809–815 Data Availability | Remove dead `anonymous.4open.science` link; add public repository URL + Zenodo concept/version DOI, MathDial source URL/license; state public open release under MIT/CC-BY-4.0 | After DOI |
| Build | Rebuild with `pdflatex → bibtex → pdflatex ×2`; verify 0 undefined refs, page count, `pdfinfo` metadata, and that author block says Independent Researcher | Public release |

Proposed public author block (confirm exact email/ORCID before use):

```latex
\author{Mohamed Ibrahim Abdelaziz}
\institute{
  Mohamed Ibrahim Abdelaziz \at
  Independent Researcher \
  \email{melsherbiny0924@gmail.com} \\
  ORCID: 0009-0008-9652-2159
}
```

If a double-blind venue is chosen later, create a separate sanitized copy then (optional `release_drafts/CITATION.anonymous.cff` retained for that possibility).

## 5.2 `README.md`

1. **Lines 15–16:** Replace anonymization statement with public-release text: independent author, Independent Researcher, public repository URL/DOI (once minted). Remove statements claiming the journal is under review or that the repo is anonymized.
2. **Line 44:** Change `benchmark_responses.json ... (n=41)` to actual record count after decision (currently 42 records / 41 unique problem IDs). Explain MathDial qid behavior.
3. **Lines 91–107 pipeline:** Update output paths (`data/results/...`), clarify `--limit 0` default = all sample vs `--limit 100`, fix resume caveat after `instance_id` change, remove/deprecate `latency_profile.py` or document it separately.
4. **Lines 123–134:** Replace "Key results (n=41...)" table with authoritative values (currently from `stats_summary.json`: n=42; not revealing 9.5→100 p<0.001; guidance 83.3→100 p=0.016; actionability 85.7→100 p=0.031; mean 78.0→96.1; κ=0.603; α=0.920) or final recomputed values. Add latency "5 clean runs" detail.
5. **Lines 138–144:** Link to `DATA_PROVENANCE.md`; state MathDial CC BY 4.0 URL/version; clarify CC-BY-4.0 coverage includes `data/benchmark_responses.json`, `data/mrbench_sample.json`, `data/results/`, `artifacts/`; Springer files third-party.
6. Add sections: "Reproducibility limits" (hosted API/model drift, missing judge labels if unresolved, quotas), "Citation" (CFF + DOI after minting), "License" summary.

## 5.3 `CITATION.cff`

- Public phase draft: `release_drafts/CITATION.public.cff` (replace `10.5281/zenodo.XXXXXXX` and repository URL placeholders; author affiliation now set to **Independent Researcher**; add `version`, `date-released`; update license note to reflect MIT code + CC-BY-4.0 paper/data; set preferred-citation type/venue appropriately since ETR&D submission was canceled/preprint status).
- `release_drafts/CITATION.anonymous.cff` is optional only if a double-blind submission is attempted later.
- Validate with `cffconvert --validate` if available (not installed here).

## 5.4 `LICENSE`

- Change line 1 copyright to the real holder (Mohamed Ibrahim Abdelaziz / The Author) for public release; remove "(anonymized for review)"; do not ship conflicting statements.
- Section 2: explicitly enumerate files/directories under CC-BY-4.0: `paper/`, `data/mrbench_sample.json`, `data/benchmark_responses.json`, `data/results/`, `artifacts/`. Exclude `data/mathdial_test.csv` from your license grant and add third-party notice: MathDial (Macina et al. 2023, https://github.com/eth-nlped/mathdial, CC BY 4.0), with changes noted (converted/derived sample). Include link to CC-BY-4.0 legal code and optionally bundled license text.
- Add Springer template notice with source/version and redistribution basis (confirm).
- Clarify that model outputs are provided under CC-BY-4.0 to the extent copyright arises; no warranty.

## 5.5 Code fixes (priority order)

1. **Stable instance ID:** In `prepare_benchmark.py`, add row-derived `instance_id` (e.g., `f"{qid}-{scenario}-{sha1(history+question)[:8]}"` or CSV row index) and include `scenario`; keep `qid` as problem ID. In `run_benchmark.py`, checkpoint key on `instance_id` (or `qid+scenario+history hash`), store it in records, and add `done_ids.add(inst["instance_id"])` after each append so within-run/resume behavior matches. Handle legacy records lacking `instance_id` with composite fallback.
2. **Missing judge labels:** In `run_benchmark.py::majority_label`, if fewer than 2 non-empty votes, mark consensus as `None`/`"insufficient"` or re-query judge; in `compute_stats.py`, compute consensus over available labels with explicit `n_judges` per record; skip missing in pairwise κ (use list of `(a,b)` where both non-empty) and report pairwise n per judge pair; add sensitivity analysis (available-judge vs complete-case) to `stats_summary.json`/artifact 15. Re-run missing judge calls for records 24/41 baselines if budget allows.
3. **RAR parity:** Extract shared RAR implementation module used by both `run_benchmark.py` and `vr_chatroom/agents/rar_moderator.py`, or clearly document in README/paper that benchmark RAR (`rar_tutor`) and PoC RAR moderator are distinct simplified implementations. Fix `_plan` transcript speaker check (`transcript` contains `Name: text`; detect low participation based on parsed names or explicit participants argument).
4. **Kernel persistence:** Add `Kernel.save_all()` writing YAML (or JSON) under lock and call after `append_decision`, `register_artifact`, `add_knowledge`; or change paper wording to in-memory with YAML import only.
5. **Stats/latency scripts:** Fix docstrings (`n=42`/actual path); remove/merge `latency_profile.py`; in `latency_from_records.py` include `n_clean` and threshold in artifact/manuscript (artifact already has it; manuscript table caption lacks it); consider reporting median/CI and rationale for threshold.
6. **Regenerate artifact 14** from final records using a no-API helper or rerun pipeline; ensure timestamps/model names match final records.
7. **Smoke tests / CI:** add `tests/test_stats.py` (fixture with 2–3 records checks Wilson/McNemar/κ against known values), `tests/test_entropy.py` (uniform vs dominant weights), `tests/test_repo_paths.py`; optional `Makefile` targets (`paper`, `prepare`, `benchmark`, `stats`, `equity`, `latency`, `check`, `manifest`).

Draft commands to run later (not executed):

```bash
# after edits
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pip install pip-tools
pip-compile --generate-hashes -o requirements.lock requirements.txt
pip freeze > requirements.lock.txt   # or use pip-compile output as lock

python code/scripts/prepare_benchmark.py
# only with API key + IP clearance:
python code/scripts/run_benchmark.py --limit 100   # resumes; fix instance_id first
python code/scripts/compute_stats.py
python code/scripts/multiparty_stress_test.py
python code/scripts/latency_from_records.py
python -m py_compile code/scripts/*.py code/vr_chatroom/*.py code/vr_chatroom/agents/*.py
python -m pytest -q   # after adding tests
```

## 5.6 Draft files created in `release_drafts/`

| File | Purpose |
|---|---|
| `release_drafts/.env.example` | Placeholder env vars (`GROQ_API_KEY=`, optional `GROQ_MODEL=`) |
| `release_drafts/Makefile` | Reproducibility targets and check/manifest |
| `release_drafts/codemeta.json` | CodeMeta metadata template with placeholders |
| `release_drafts/CITATION.anonymous.cff` | Optional anonymized CFF (not needed for current public release) |
| `release_drafts/CITATION.public.cff` | Public-release CFF template (DOI/repo placeholders) |
| `release_drafts/DATA_PROVENANCE.md` | Provenance/licensing/attribution template for MathDial/MRBench/Springer |

## 5.7 Metadata updates

- Zenodo/GitHub description: mirror CFF abstract/title/keywords; add "contains third-party MathDial test split under CC BY 4.0; code MIT; paper/data CC-BY-4.0".
- Add `DATA_PROVENANCE.md`, `requirements.lock`/lockfile, optional `SHA256SUMS` generated from final archive contents.
- Add a `NOTICE`/provenance header note for `data/mathdial_test.csv` without altering dataset semantics.
- Consider `tests/` + `.github/workflows/ci.yml` (offline tests only; never call live API in CI; mock `_chat`).

---

# 6. DOI archival playbook (Zenodo + GitHub recommended)

**Important:** open release/defensive publication is author-approved; mint the public DOI after scientific/engineering fixes (§3, §5) are complete and the archive is clean. There is no anonymity embargo or patent hold. Use real public identity (Independent Researcher); do not include internal audit/prompt drafts or `.env` files in the archived snapshot.

## 6.1 Choose repository

- **Primary recommendation:** Zenodo for the archived snapshot + DOI (free, CERN-operated, supports GitHub release integration, versioned DOIs, concept DOI, software/dataset resource types). GitHub for the working repo/releases. Alternative: Figshare/OSF (no institutional or journal requirement applies at present; confirm any future venue policy).

## 6.2 Pre-deposit cleanup (public phase)

```bash
cd /home/melsherbiny/projects/VRChat-main
rm -rf PUBLICATION_RELEASE_PROMPT.md PUBLICATION_RELEASE_AUDIT.md release_drafts  # or move outside archive
# ensure no .env, no kernel_state runtime files, no __pycache__, no secrets
find . -name '.env' -o -name '__pycache__' -o -name '*.pyc' -o -name 'kernel_state'
git init -b main
git config user.name "Mohamed Ibrahim Abdelaziz"  # public identity (Independent Researcher)
git config user.email "<public-contact-email>"     # use author-approved public email
git add .
git commit -m "AMX-FL/RAR reproducibility artifact v1.0.0"
git tag -a v1.0.0 -m "Software/data release for ETR&D manuscript"
git archive --format=zip --prefix=amx-fl-rar-v1.0.0/ v1.0.0 -o ../amx-fl-rar-v1.0.0.zip
sha256sum ../amx-fl-rar-v1.0.0.zip > ../amx-fl-rar-v1.0.0.zip.sha256
```

(Defensive publication: push to a public repo/release under the author's chosen public identity, then archive the release on Zenodo. Keep `.env`, `kernel_state/`, and internal audit/prompt drafts out of the commit/archive.)

## 6.3 Zenodo metadata template

```yaml
title: "AMX-FL / RAR: Reproducibility package for Designing an Agentic Moderator for Immersive Flipped Learning"
upload_type: software          # or dataset for a separate deposit; consider two DOIs (software + data)
publication_date: "YYYY-MM-DD"
creators:
  - name: "Abdelaziz, Mohamed Ibrahim"
    affiliation: "Independent Researcher"
    orcid: "0009-0008-9652-2159"
description: |
  Reproducibility package for the manuscript "Designing an Agentic Moderator for
  Immersive Flipped Learning: The Retrieve-Augmented Reflection (RAR) Architecture"
  (ETR&D). Contains manuscript source/PDF, reference WebXR chatroom implementation,
  benchmark/statistics/equity/latency scripts, generated responses and derived results.
  Code is MIT-licensed; paper, generated data and artifacts are CC-BY-4.0.
  Includes the MathDial test split (Macina et al., 2023) under CC BY 4.0.
keywords:
  - agentic artificial intelligence
  - agent architecture
  - collaborative learning
  - flipped classroom
  - virtual reality
  - participation equity
  - retrieval-augmented generation
  - LLM-as-judge
license: "MIT"        # use custom/other rights note if deposit mixes CC-BY-4.0 components; list license files in archive
language: "eng"
version: "v1.0.0"
related_identifiers:
  - identifier: "10.xxxx/journal-doi"   # after paper publication
    relation: "isSupplementTo"
    resource_type: "publication-article"
  - identifier: "https://github.com/<org-or-anon>/VRChat"
    relation: "isSupplementedBy"
    resource_type: "software"
notes: "Mixed licensing: code MIT; paper, generated data, artifacts CC-BY-4.0; MathDial subset third-party CC-BY-4.0 with attribution."
```

**Concept DOI vs version DOI:** Zenodo assigns a **concept DOI** for all versions and a **version DOI** per upload/release. Cite the concept DOI in README/CITATION for "latest"; cite the version DOI in the manuscript snapshot/Data Availability if reproducibility requires exact version. Record both in README "Citation" section and paper Data Availability.

## 6.4 Step-by-step

1. Complete fixes/checks (§3, §5); regenerate outputs; finalize version tag `v1.0.0` (semver policy: `MAJOR.MINOR.PATCH`; bump for data/code changes).
2. Create archive zip + SHA256 (§6.2); verify zip contents exclude `.env`, `kernel_state/`, audit/prompt files, caches.
3. In Zenodo: New upload → Upload zip → fill metadata template (Independent Researcher affiliation) → Publish (open release is author-approved; no embargo) → record **version DOI** and **concept DOI**.
4. If using GitHub–Zenodo integration: connect repo, create GitHub release matching tag `v1.0.0`, Zenodo archives automatically and mints DOI; still verify archive excludes unwanted files and metadata/license matched.
5. Update files with DOI (new commit/release if repo changed):
   - `README.md`: citation block + DOI badge + link; "Archived at Zenodo DOI: …".
   - `CITATION.cff`: `doi`, `repository-code`, `version`, `date-released`, authors.
   - `paper/manuscript.tex` Data Availability: "Code, data, and artifacts are available at https://doi.org/10.5281/zenodo.XXXXXXX (concept DOI) / version DOI …; MathDial available at original repository/license." Rebuild PDF; if manuscript already accepted, coordinate with journal production/erratum/addendum per journal policy (do not alter accepted version post-submission without editor approval—check ETR&D policy).
6. Update Zenodo metadata related identifiers with journal DOI once paper published; link GitHub release notes to DOI.
7. Archive checksums (`SHA256SUMS`), model prompt/output records, exact environment lock, and a `RELEASE_NOTES.md`.

## 6.5 What remains non-public (no anonymity requirement now)

- **Secrets only:** `.env`, `GROQ_API_KEY`, any local runtime state (`code/vr_chatroom/kernel_state/`), caches, and internal working files (`PUBLICATION_RELEASE_PROMPT.md`, `PUBLICATION_RELEASE_AUDIT.md`, `release_drafts/`) unless intentionally moved to docs.
- Author identity can be public now (declared identity; Independent Researcher; no AASTMT affiliation). The `anonymous.4open.science` link is dead and should be removed — not relied on.
- No embargo needed: defensive publication / open release is intentional. Do not include audit/prompt drafts with local paths in the archived snapshot.
- If the author later submits to a double-blind venue, prepare an anonymized mirror then; the optional `CITATION.anonymous.cff` draft is retained only for that possibility.

---

# 7. Research and follow-up brief (defensive publication / open release)

## 7.1 Defensive-publication / prior-art record

The author selected defensive publication / open release only (no patent filing). Maintain a dated internal record for provenance and future research:
- **Title:** Agentic Retrieve-Augmented Reflection moderator with token-weighted participation-equity control for immersive collaborative learning.
- **Problem:** scalable real-time pedagogical moderation in VR flipped classrooms; dominance/superficial discourse; low-latency/equity constraints.
- **Technical elements:** Plan–Retrieve–Reason–Reflect loop with reflect-before-utterance; token-weighted normalized Shannon entropy trigger + invitation-to-lowest-contributor + re-measure; kernel decision/artifact logging across moderator/tutor/evaluator agents; WebXR chatroom embodiment; evaluation protocol (MRBench/MathDial DAMR + 3-judge panel + synthetic equity stress-test).
- **Prior art / disclosures:** MathDial, MRBench, Reflexion, ReAct, plan-and-execute, RAG, multi-agent orchestration, Shannon entropy/equity metrics; the canceled journal submission did not go public; `anonymous.4open.science` link is not working; record the public release date/DOI as the defensive-publication timestamp once minted.
- **Authorship/contributors:** independent author (no AASTMT affiliation); list any future contributors and roles.
- **Evidence:** dated git commits, experiment logs, model IDs/dates, prompt versions, raw outputs (`benchmark_responses.json`), results JSON, device/implementation notes.
- **Variants documented for future work:** speaker-level vs token-weighted entropy triggers, alternative invitation policies, kernel schemas, latency mitigations (stage fusion/quantized planner/speculative pre-draft), thresholds/adaptation.
- **Ownership/funding:** independent project; manuscript acknowledgment says no specific grant; confirm no third-party employer claims.

## 7.2 Research roadmap

1. **Resolve evaluation validity first:** finalize analysis unit/missing-label handling; run full sample (with paid API tier) after fixing instance IDs; add human rater subset to validate LLM judges (manuscript currently LLM-only); report sensitivity analyses and model/API drift.
2. **Controlled VR human study (manuscript §Planned Controlled Experiment):** preregister on OSF/AsPredicted (design, conditions, primary outcomes: participation equity/H_norm, learning gains, discourse quality; sample size/power; stopping rules; exclusion criteria); obtain IRB/ethics approval; consent/data-management plan; anonymize participant data; register before data collection. Pilot first.
3. **Software paper / artifact badge:** prepare JOSS or similar short software paper if code reaches journal-testable quality (tests, docs, examples, license, version); target ACM/IEEE artifact evaluation badges if submitting to relevant venue; or use ETR&D registered report/empirical follow-up.
4. **Related publications:** (a) architecture/methods paper (current; submission canceled, revise/resubmit or preprint); (b) equity metric + validation paper; (c) VR system/demo paper; (d) benchmark/dataset note or replication; (e) results of controlled study. No patent application is planned; the DOI-timestamped open release serves as the defensive publication. Keep cross-citations and DOI links updated.
5. **Grant/funding follow-up:** use preliminary results/DOI in grant proposals; highlight reproducible artifact, equity instrumentation, and planned human study; note limitations honestly (LLM judges, synthetic stress-test, small n).
6. **Preservation & reproducibility:** freeze prompts/model snapshots per date, archive API outputs, publish versioned releases with DOIs, pin dependencies, document hosted-model drift; keep an experiment log linking paper tables to exact JSON records/scripts.

## 7.3 Risk register

- **IP loss via premature disclosure** (any public upload/preprint/DOI before filing) — mitigate via HOLD 1/4 and counsel review.
- **Anonymity only if a future double-blind submission is attempted** — current PDF/TeX identify the author; no action needed for public release, but build a sanitized copy before any future double-blind venue; exclude audit/prompt files from public archive.
- **Scientific credibility risk** — stale README numbers, stale artifact 14, n mismatch, missing judge labels, benchmark-vs-reference RAR mismatch, unpersisted kernel claim; fix or disclose before archival.
- **Legal/licensing risk** — mixed licenses/attribution for MathDial/Springer; institutional ownership; confirm and add notices.
- **Model drift/non-reproducibility** — hosted models change/deprecate; archive raw outputs/prompts/model IDs/dates; note non-determinism; do not promise byte-identical regeneration.
- **Human-subjects ethics** — planned VR study requires IRB/consent/privacy/preregistration; no human data currently present.

---

# 8. Open questions originally posed (answers recorded in §9; retained for traceability)

1. What is the current manuscript status (submitted to ETR&D / under review / accepted / rejected), and is double-blind anonymity still active?
2. Which configuration should be prepared now: **anonymous review**, **public post-acceptance**, or both (split configs recommended)?
3. Do you intend to pursue **patent protection**? If yes, has any provisional/priority filing occurred, and is there an institutional IP office/policy at AASTMT to involve before public release? (Do not publicly upload/preprint/mint DOI until cleared.)
4. Is `https://anonymous.4open.science/r/amx-fl-rar` live, when was it created, and does it contain the current un-anonymized PDF/identity? If live/public, treat as a disclosure event for IP counsel.
5. How should the sample be resolved: keep all **42 dialogue rows from 41 unique problem IDs** with correlation caveat and corrected wording/resume key, or dedupe to one dialogue per problem (or resample/rerun)? If rerunning full sample, do you have paid Groq/API budget and desired model versions to pin?
6. For the two baseline records with missing judge labels (indices 24 and 41): re-run the missing judge calls (preferred), exclude those items, or keep available-judge consensus with explicit disclosure/sensitivity analysis? Approve fixing κ computation to exclude missing values and recomputing stats.
7. Should README key results be updated to match `stats_summary.json`/manuscript (recommended: 9.5→100, 83.3→100 p=0.016, 85.7→100 p=0.031, mean 78.0→96.1, κ=0.603, α=0.920) or do you have another authoritative run/data file not in repo? (README currently cites 9.8/85.4/87.8/79.6/96.0/κ=0.49.)
8. Should the benchmark RAR (`run_benchmark.py::rar_tutor`) and reference `vr_chatroom` RAR moderator be unified in code now, or is a documented distinction acceptable? Should `kernel.py` be made persistent to support the paper's "persistent kernel" claim, or should the paper wording be softened?
9. Do you approve the proposed license/provenance updates (add `DATA_PROVENANCE.md`, explicit MathDial CC BY 4.0 attribution/url, clarify CC-BY coverage of `data/benchmark_responses.json` and `mrbench_sample.json`, embed/link full CC-BY-4.0, Springer template note)? Any institutional/licensing constraints?
10. Which DOI archive do you prefer (Zenodo recommended, Figshare/OSF/institutional alternative)? Do you want separate DOIs for software vs data, and what version label/release date should be used? Do you have an ORCID/affiliation update or real author list beyond the current sole author?
11. Should the audit/prompt/draft files (`PUBLICATION_RELEASE_PROMPT.md`, `PUBLICATION_RELEASE_AUDIT.md`, `release_drafts/`) be kept out of the public archive (recommended) or included under docs?
12. For the planned VR controlled study: IRB/ethics status, target venue for preregistration, any intended collaborators/co-authors, and consent/data-sharing plan?
13. Should `latency_from_records.py` (n=5, 3 s threshold) remain the primary latency result with manuscript disclosure, or do you want to collect a larger clean latency sample and replace it? Should `latency_profile.py` be removed or merged?
14. What is the intended permanent repository URL/GitHub organization (or anonymous repo workflow) and do you consent to the commands/edits in §5 once blockers are resolved?

---

# 9. Author decisions received (2026-12-15)

| Open question (§8) | Author answer | Effect on plan |
|---|---|---|
| 1. Manuscript/review status | Journal submission attempt **completely canceled** to continue development/extensions | No active double-blind review; target venue/revision plan TBD; remove "under review" metadata |
| 2. Anonymous vs public config | Public identity is fine; identity placement can be adjusted later | Use declared public identity; optional anonymous draft not needed now |
| 3. Patent intent/filing | **No patent filing yet; defensive publication / open release only** | Strategy B selected; no IP hold; public DOI release intentionally creates prior art; do not add patent claims |
| 4. Anonymous link status | **Not working** | Not a public disclosure; remove dead link from manuscript/README |
| 5. Affiliation/ownership | **Not affiliated with AASTMT; project independently ideated and implemented** | Change author affiliation to **Independent Researcher**; remove AASTMT from manuscript/drafts; confirm name/email/ORCID for public metadata |
| 6. API key | Will be provided when asked | Can re-run missing judge labels / full benchmark when ready; ask before spending API calls |
| 7. Identity placement | Can navigate later | Keep identity values centralized in CFF/manuscript/README and draft public versions now |

## Remaining decisions / questions after update

1. **Scientific analysis unit:** keep all 42 dialogue records (from 41 unique MathDial problem IDs, one repeated problem across two scenarios) with correlation caveat + corrected resume key, or dedupe to one dialogue per problem / rerun full sample? (Recommended for rigor: keep 42 only with explicit caveat and sensitivity analysis, or dedupe/resample unique problems and recompute all stats.)
2. **Missing judge labels:** provide `GROQ_API_KEY` so the 2 baseline records (indices 24 and 41) can be re-judged by the missing model(s), or approve excluding them / reporting fallback with sensitivity analysis? Also approve fixing κ computation to handle missing values.
3. **Public identity details:** confirm the exact public metadata: name "Mohamed Ibrahim Abdelaziz", affiliation "Independent Researcher" (no AASTMT), email shown in manuscript (`melsherbiny0924@gmail.com`) and ORCID `0009-0008-9652-2159` (as in manuscript)?
4. **Venue/next submission:** since ETR&D submission was canceled, do you want the manuscript formatted for another journal/preprint (e.g., arXiv/EdArXiv preprint + DOI archive), or keep as working paper while extending the project?
5. **API key scope:** if provided, should the run cover only the missing judge calls for the 2 records, or also a fresh full run (`--limit 100`, paid tier) after fixing `instance_id`/dedup logic? (Full rerun gives clean independent sample and fixes n concerns; costs API calls/time.)
6. **Targeted code/paper fixes:** approve applying the concrete edits in §5 (including benchmark/reference RAR parity, kernel persistence, README/results corrections, artifact 14 regeneration, license/provenance, requirements lock/tests) in the next step?
7. **Public archive inclusion:** confirm excluding `PUBLICATION_RELEASE_PROMPT.md`, `PUBLICATION_RELEASE_AUDIT.md`, and `release_drafts/` from the public archive (or moving selected docs to `docs/`)?
8. **DOI timing:** mint Zenodo DOI after fixes (recommended) or immediately for current state with later versions? Separate software vs data DOIs or one combined record?
9. **Controlled VR study:** target preregistration venue/IRB plan and whether to include as planned experiment in revised manuscript.

---

*End of audit. No external actions were taken; no source files were modified except creating this audit, `PUBLICATION_RELEASE_PROMPT.md`, and `release_drafts/`.*

---

# 10. Major upgrade delta (2026-12-17)

A major repository upgrade (AMX-FL 2.0 + versioned evaluation v2/v3) landed after §9. This section supersedes affected audit findings; §§1–8 remain historical record.

## Verified new state

- New package `src/amxfl/` (57 Python files) implementing AMX-FL 2.0 M1–M5: core contracts/state/events/registry/store, provider abstraction, policy engine/RAR catalog, fail-closed validation, deterministic orchestration/recovery/tracing, knowledge/retrieval/evaluation, agents, observability, governance (auth/consent/redaction/retention/audit), transport-agnostic WebXR gateway.
- `pyproject.toml` (Pydantic v2, PyYAML; optional `http`/`dev`) replaces root `requirements.txt` (removed). Existing root `.venv` works; **`133 passed in 1.19s`** on 2026-12-17.
- Frozen `benchmarks/v1/` + `legacy/` preserved with SHA256SUMS (verified). New deterministic `benchmarks/v2/` and `benchmarks/v3/` generated trees; all three manifests/checksums verified.
- v3 re-judge capture: 3 Groq calls on 2026-12-17 fill only 24 previously missing baseline judge cells at source records 24/41; raw responses, prompt/request/response hashes, parameters, limitations in `benchmarks/v3/rejudge/`; no secrets stored; regeneration is offline/deterministic given capture.
- Root metadata reconciled to public independent author: `README.md`, `CITATION.cff`, `codemeta.json`, `LICENSE`, `DATA_PROVENANCE.md`; AASTMT removed there; mixed MIT/CC-BY licensing explicit; MathDial CC BY 4.0 attribution added; `release_drafts/` now superseded/stale duplicates.
- Still no `.git` repository. `.venv/`, `.pytest_cache/`, `__pycache__/`, egg-info, `release_drafts/`, `PUBLICATION_*` must be excluded from public archive.

## How the picture changes

### Previously blocking issues — resolved or superseded

| Old issue | New status |
|---|---|
| n=42 vs n=41 confusion / duplicate-qid instance keying | Canonical instance IDs and repeated-problem sensitivity disclosed; primary n=42 records / 41 unique problem IDs; v2/v3 normalize legacy data read-only. |
| Missing judge labels (24 cells) / invalid three-judge consensus | v3 re-judge fills all 24 cells; 0 missing of 2016; provenance/limitations documented; IRR recomputed missing-aware. |
| Stale README results / stale artifact 14 | README rewritten around versioned v2/v3; v1 stale artifact retained only as frozen historical record with disclosures. |
| Local post-hoc latency filter as headline | Primary latency now all 42 records with full distribution; legacy 3 s subset n=5 reported only as sensitivity. |
| Equity metric roster/tutor-turn flaw | Metric v2 includes zero-token roster participants and excludes tutor turns; results restated as mechanism simulation with stipulated replies. |
| Engineering gaps: no tests/docs/package/metadata/provenance | Tests, docs M0–M5, `pyproject.toml`, codemeta, provenance, license/citation metadata added. |
| RAR/kernel single-implementation/persistence concern | New AMX-FL 2.0 framework provides structured agents/orchestration/governance; old PoC frozen under `legacy/`. Paper must be rewritten to match this new system and claims. |

### New/remaining blockers (now mostly manuscript synchronization + release hygiene)

1. **Manuscript is stale and contradicts v3/current repo** (`paper/` untouched since 2026-09-13):
   - Still lists **AASTMT affiliation** (author states Independent Researcher), says anonymous link, “under review” framing, old IEEE comment, expected Zenodo only on acceptance.
   - Still reports v1 numbers: not-revealing 9.5→100 (unchanged in v3), but **guidance 83.3→100 p=0.016** and **actionability 85.7→100 p=0.031** are now **p=0.062 (not significant)** in v3; mean **78.0→96.1** vs v3 **79.89→96.65**; IRR κ .60/α .92 vs v3 **κ .623/α .9044**; n=42 per dimension ignores v3 tie exclusions (some dimensions n=41).
   - Latency section highlights clean subset ~3.97 s while v3 primary is all 42: **mean 24,179.5 ms, median 14,473 ms, max 464,606 ms** (legacy 5-record subset sensitivity only).
   - Equity v3: **0.6083→0.7423 (+0.1341), 50/50 triggered and improved** (vs v1 0.669→0.754, 44/50); text/method must update to metric v2.
   - Still describes old WebXR PoC/kernel as reference implementation, not AMX-FL 2.0 framework (M1–M5), governance/gateway, deterministic validation/orchestration.
2. **Root metadata version/date stale:** `CITATION.cff`/`codemeta.json` say version 1.0.0 / date 2026-12-15, but v3 evidence is dated 2026-12-17; choose final artifact version/date (e.g., v2.0.0 or v1.1.0) before minting DOI.
3. **`release_drafts/` is obsolete** and contradicts root metadata (old affiliation/placeholders); delete or archive outside public repo. Audit/prompt files updated internally only.
4. **No git repo yet**; original audit doesn't reflect new docs/test suite. Add checksums for new root files/snapshot at release time; ensure `.venv`, caches, internal docs excluded.
5. **Springer template redistribution caveat remains**; confirm before public archive.
6. **Live re-judge reproducibility limitation remains** (hosted reasoning models non-deterministic; single saved capture); disclose in manuscript, not just README.

## Revised bottom line

- **Scientific/engineering readiness jumped from blocked to near-ready.** Defensive-publication/open-release strategy is unchanged and now has a stronger, testable artifact (framework + governance + versioned evidence).
- **The main remaining publication blocker is the manuscript itself:** it must be revised to AMX-FL 2.0 + v2/v3 results and honest limitations before a public DOI snapshot. No IP/anonymity blocker remains.
- Recommended immediate next step: revise `paper/manuscript.tex`/PDF (identity/affiliation, remove dead link/under-review framing, v3 stats/tables including loss of significance for guidance/actionability, full latency distribution, metric v2 equity, AI-governance/framework sections), update root metadata version/date, remove/ignore obsolete `release_drafts/`, verify tests + manifests, initialize public git repo, then archive on Zenodo and mint DOI.
