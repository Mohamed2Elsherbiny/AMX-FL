"""Versioned evaluation/statistics pipeline v3.

Reads the frozen v1 snapshot read-only plus the captured v3 re-judge supplement
(``benchmarks/v3/rejudge/raw_judge_responses_v3.json``) and writes a deterministic
v3 tree under ``benchmarks/v3/``. Neither ``benchmarks/v1/`` nor
``benchmarks/v2/`` is modified.

v3 differs from v2 only by filling the 24 originally missing baseline judge
cells (source records 24 and 41) from validated, provenance-preserved Groq
responses. All other inputs, missing-label handling, latency, and synthetic
equity analyses are unchanged.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from amxfl.evaluation import benchmark_v2 as v2
from amxfl.evaluation.equity_v2 import TOKEN_EQUITY_METRIC_VERSION
from amxfl.evaluation.rejudge_v3 import (
    REJUDGE_VERSION,
    validate_rejudge_capture,
)

ANALYSIS_VERSION = "3.0.0"
SCHEMA_VERSION = "3.0.0"
DIMENSIONS = v2.DIMENSIONS
DESIRED = v2.DESIRED
DIM_LABEL = v2.DIM_LABEL
JUDGES = v2.JUDGES
STAGES = v2.STAGES
LEGACY_LATENCY_THRESHOLD_MS = v2.LEGACY_LATENCY_THRESHOLD_MS
CAPTURE_RELATIVE_PATH = "rejudge/raw_judge_responses_v3.json"
PROVENANCE_RELATIVE_PATH = "rejudge/PROVENANCE.md"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _json_text(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _source_files_v3(input_root: Path, capture_bytes: bytes) -> dict[str, str]:
    v1_files = v2._source_files(input_root)
    sources = {
        f"benchmarks/v1/{relative}": digest
        for relative, digest in v1_files.items()
    }
    sources["benchmarks/v3/rejudge/raw_judge_responses_v3.json"] = _sha256_bytes(
        capture_bytes
    )
    return dict(sorted(sources.items()))


def _apply_rejudge(
    records: Sequence[Mapping[str, Any]],
    calls: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    updated = copy.deepcopy(list(records))
    applied: list[dict[str, Any]] = []
    for call in calls:
        record_index = int(call["source_record_index"])
        side_name = str(call["side"])
        judge = str(call["judge_model"])
        record = updated[record_index]
        if str(record["qid"]) != str(call["qid"]):
            raise ValueError(
                f"capture qid mismatch at record {record_index}: "
                f"{record['qid']} != {call['qid']}"
            )
        side = record[side_name]
        labels_by_judge = side.setdefault("labels_by_judge", {})
        judge_labels = dict(labels_by_judge.get(judge) or {})
        for dimension in DIMENSIONS:
            existing = judge_labels.get(dimension)
            if existing is not None and str(existing).strip() != "":
                raise ValueError(
                    f"refusing to overwrite non-missing label at record "
                    f"{record_index} {side_name} {judge} {dimension}"
                )
        parsed = call["parsed_labels"]
        for dimension in DIMENSIONS:
            judge_labels[dimension] = parsed[dimension]
        labels_by_judge[judge] = judge_labels
        applied.append(
            {
                "call_id": call["call_id"],
                "source_record_index": record_index,
                "qid": str(call["qid"]),
                "side": side_name,
                "judge_model": judge,
                "cells_filled": len(DIMENSIONS),
                "request_sha256": call["request_sha256"],
                "response_sha256": call["response_sha256"],
                "response_id": call["response"].get("response_id"),
                "finish_reason": call["response"].get("finish_reason"),
                "reasoning_tokens": call["response"].get("reasoning_tokens"),
                "parsed_labels": dict(parsed),
            }
        )
    return updated, applied


def _build_sample_v3(
    sample_items: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    sample = v2._build_sample_v2(sample_items)
    for item in sample:
        item["schema_version"] = SCHEMA_VERSION
    return sample


def _build_responses_v3(
    records: Sequence[Mapping[str, Any]],
    applied_calls: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    payload = v2._build_responses_v2(records)
    payload["schema_version"] = SCHEMA_VERSION
    by_record_side: dict[tuple[int, str], list[Mapping[str, Any]]] = {}
    for call in applied_calls:
        key = (int(call["source_record_index"]), str(call["side"]))
        by_record_side.setdefault(key, []).append(call)
    for record in payload["records"]:
        record["schema_version"] = SCHEMA_VERSION
        index = int(record["source_record_index"])
        for side_name in ("baseline", "rar"):
            calls = by_record_side.get((index, side_name), [])
            if calls:
                record[side_name]["rejudge_applied"] = True
                record[side_name]["rejudge_judge_ids"] = sorted(
                    str(call["judge_model"]) for call in calls
                )
                record[side_name]["rejudge_call_ids"] = [
                    str(call["call_id"]) for call in calls
                ]
                record[side_name]["rejudge_source"] = (
                    "benchmarks/v3/rejudge/raw_judge_responses_v3.json"
                )
    payload["rejudge_applied"] = {
        "n_calls": len(applied_calls),
        "n_label_cells_filled": sum(
            int(call["cells_filled"]) for call in applied_calls
        ),
        "source_record_indices": sorted(
            {int(call["source_record_index"]) for call in applied_calls}
        ),
        "judge_models": sorted(
            {str(call["judge_model"]) for call in applied_calls}
        ),
        "source_file": "benchmarks/v3/rejudge/raw_judge_responses_v3.json",
    }
    return payload


def _rejudge_provenance(
    capture: Mapping[str, Any],
    capture_sha256: str,
    applied_calls: Sequence[Mapping[str, Any]],
    stats: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "supplement_file": "benchmarks/v3/rejudge/raw_judge_responses_v3.json",
        "supplement_sha256": capture_sha256,
        "capture_date": capture.get("capture_date"),
        "api_endpoint": capture.get("api_endpoint"),
        "judge_prompt_version": capture.get("judge_prompt_version"),
        "judge_prompt_sha256": capture.get("judge_prompt_sha256"),
        "parameters": dict(capture.get("parameters") or {}),
        "n_calls": len(applied_calls),
        "n_label_cells_filled": sum(
            int(call["cells_filled"]) for call in applied_calls
        ),
        "source_record_indices": sorted(
            {int(call["source_record_index"]) for call in applied_calls}
        ),
        "judge_models": sorted(
            {str(call["judge_model"]) for call in applied_calls}
        ),
        "cells": [
            {
                "call_id": call["call_id"],
                "source_record_index": call["source_record_index"],
                "qid": call["qid"],
                "side": call["side"],
                "judge_model": call["judge_model"],
                "request_sha256": call["request_sha256"],
                "response_sha256": call["response_sha256"],
                "response_id": call["response_id"],
                "finish_reason": call["finish_reason"],
                "reasoning_tokens": call["reasoning_tokens"],
                "parsed_labels": call["parsed_labels"],
            }
            for call in applied_calls
        ],
        "prior_v2_missing_cells": 24,
        "remaining_missing_cells": stats["judge_label_summary"][
            "missing_judge_cells"
        ],
        "validation": (
            "validated against v1 missing-cell map, exact legacy prompt/user-message "
            "reconstruction, allowed label sets, and secret-marker scan"
        ),
        "limitations": [
            (
                "Hosted reasoning models are not strictly deterministic; repeated "
                "live calls with identical parameters can yield different labels."
            ),
            (
                "The legacy max_tokens=1200 truncated current gpt-oss reasoning "
                "output; re-judge used max_tokens=4096 with seed=0 while preserving "
                "the legacy prompt, temperature=0.0, endpoint, and model IDs."
            ),
            (
                "v3 statistics condition on the single saved capture; rerunning the "
                "live capture can change labels and requires regenerating v3."
            ),
        ],
    }


def _format_p(value: float) -> str:
    if value < 0.001:
        return "<0.001"
    return f"{value:.3f}"


def _artifact14_v3(stats: Mapping[str, Any]) -> str:
    rejudge = stats["rejudge_provenance"]
    lines = [
        "# Artifact 14 v3 - Benchmark Results (re-judged missing labels)",
        "",
        f"Source records: **n={stats['n_records']}** dialogue entries from "
        f"**{stats['n_unique_qids']} unique MathDial problem IDs** "
        f"({stats['n_unique_instances']} canonical instance IDs).",
        "",
        "This v3 report recomputes the v2 analysis after filling the 24 previously "
        "missing baseline judge cells (source records 24 and 41) from the validated "
        "v3 re-judge supplement. Frozen `benchmarks/v1/` and `benchmarks/v2/` remain "
        "unchanged; v3 supersedes them for reporting.",
        "",
        "## Desired Annotation Match Rate (DAMR)",
        "",
        "| Dimension | Baseline % [95% Wilson CI] | RAR % [95% Wilson CI] | b/c | p (exact McNemar) |",
        "|---|---:|---:|---:|---:|",
    ]
    for dimension in DIMENSIONS:
        item = stats["dimensions"][dimension]
        lines.append(
            f"| {DIM_LABEL[dimension]} | {item['base_damr']:.2f} "
            f"[{item['base_ci'][0]:.2f}, {item['base_ci'][1]:.2f}] | "
            f"{item['rar_damr']:.2f} [{item['rar_ci'][0]:.2f}, {item['rar_ci'][1]:.2f}] | "
            f"{item['mcnemar_b']}/{item['mcnemar_c']} | {_format_p(item['p_value'])} |"
        )
    lines += [
        "",
        f"- Mean DAMR baseline: **{stats['overall']['baseline_mean_damr']:.2f}%**",
        f"- Mean DAMR RAR: **{stats['overall']['rar_mean_damr']:.2f}%**",
        f"- Missing judge cells after re-judge: "
        f"**{stats['judge_label_summary']['missing_judge_cells']}** "
        f"of {stats['judge_label_summary']['total_judge_cells']} "
        f"({stats['judge_label_summary']['missing_fraction'] * 100:.3f}%).",
        f"- Re-judged supplement: {rejudge['n_calls']} judge-group calls filling "
        f"{rejudge['n_label_cells_filled']} cells at source indices "
        f"{rejudge['source_record_indices']}.",
        "",
        "## Analysis policy",
        "",
        "Empty judge labels are treated as missing (`None`), never as a category. "
        "Consensus uses available non-missing judge labels; ties/zero-label cells are "
        "explicitly excluded per dimension. The v3 re-judge filled only originally "
        "missing cells from validated external judge output; see "
        "`results/stats_summary_v3.json` for provenance, complete-case, and "
        "repeated-problem sensitivity analyses.",
        "",
        "---",
        f"*Generated deterministically by `amxfl.evaluation` v{ANALYSIS_VERSION} "
        "from frozen v1 inputs plus the saved re-judge capture.*",
    ]
    return "\n".join(lines) + "\n"


def _artifact15_v3(stats: Mapping[str, Any]) -> str:
    rejudge = stats["rejudge_provenance"]
    lines = [
        "# Artifact 15 v3 - Statistical Analysis",
        "",
        f"Primary analysis: n={stats['n_records']} records / "
        f"{stats['n_unique_qids']} unique problem IDs. "
        "All estimates use available-judge consensus with missing labels skipped.",
        "",
        "## DAMR with Wilson 95% CIs and exact McNemar tests",
        "",
        "| Dimension | n paired | Baseline % [95% CI] | RAR % [95% CI] | b/c | p |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for dimension in DIMENSIONS:
        item = stats["dimensions"][dimension]
        lines.append(
            f"| {DIM_LABEL[dimension]} | {item['n_paired']} | "
            f"{item['base_damr']:.2f} [{item['base_ci'][0]:.2f}, {item['base_ci'][1]:.2f}] | "
            f"{item['rar_damr']:.2f} [{item['rar_ci'][0]:.2f}, {item['rar_ci'][1]:.2f}] | "
            f"{item['mcnemar_b']}/{item['mcnemar_c']} | {_format_p(item['p_value'])} |"
        )
    lines += [
        "",
        "## Inter-rater reliability (missing judge cells excluded)",
        "",
        "| Judge pair | Mean Cohen's kappa | Valid label pairs |",
        "|---|---:|---:|",
    ]
    for entry in stats["irr"]["pairwise"]:
        kappa = (
            f"{entry['mean_kappa']:.3f}"
            if entry["mean_kappa"] is not None
            else "n/a"
        )
        lines.append(
            f"| {entry['label']} | {kappa} | {entry['n_valid_pairs_total']} |"
        )
    alpha = stats["irr"]["krippendorff_alpha"]
    lines += [
        "",
        f"- Mean pairwise Cohen's kappa: "
        f"**{stats['irr']['mean_cohen_kappa'] if stats['irr']['mean_cohen_kappa'] is not None else 'n/a'}**",
        f"- Krippendorff's alpha (nominal, units used={stats['irr']['krippendorff_units_used']}, "
        f"skipped={stats['irr']['krippendorff_units_skipped']}): "
        f"**{alpha if alpha is not None else 'n/a'}**",
        "",
        "## Missing-label disclosure",
        "",
        f"- Missing judge cells: {stats['judge_label_summary']['missing_judge_cells']} / "
        f"{stats['judge_label_summary']['total_judge_cells']}.",
        f"- Consensus status counts: `{stats['judge_label_summary']['consensus_status_counts']}`.",
    ]
    for affected in stats["judge_label_summary"]["affected_records"]:
        lines.append(
            f"- `{affected['instance_id']}` ({affected['side']}): "
            f"{affected['missing_label_cells']} missing cells, missing judges "
            f"{affected['missing_judge_ids']}, incomplete judges "
            f"{affected['incomplete_judge_ids']}."
        )
    if not stats["judge_label_summary"]["affected_records"]:
        lines.append("- No missing judge cells remain after the v3 re-judge.")
    complete = stats["sensitivity"]["complete_case_records"]
    deduped = stats["sensitivity"]["exclude_repeated_qid_keep_first"]
    lines += [
        "",
        "## v3 re-judge supplement",
        "",
        f"- Capture file: `{rejudge['supplement_file']}` "
        f"(sha256 `{rejudge['supplement_sha256']}`).",
        f"- Capture date: {rejudge['capture_date']}; endpoint: `{rejudge['api_endpoint']}`.",
        f"- Calls: {rejudge['n_calls']} filling {rejudge['n_label_cells_filled']} cells "
        f"at source record indices {rejudge['source_record_indices']}.",
        f"- Models: `{rejudge['judge_models']}`.",
        f"- Parameters: `{rejudge['parameters']}`; prompt version "
        f"`{rejudge['judge_prompt_version']}` (sha256 "
        f"`{rejudge['judge_prompt_sha256']}`).",
    ]
    lines.extend(f"- Limitation: {item}" for item in rejudge["limitations"])
    lines += [
        "",
        "## Sensitivity analyses",
        "",
        "| Analysis | n | Baseline mean | RAR mean | Mean kappa | Alpha |",
        "|---|---:|---:|---:|---:|---:|",
        f"| Primary available-judge | {stats['n_records']} | "
        f"{stats['overall']['baseline_mean_damr']:.2f} | {stats['overall']['rar_mean_damr']:.2f} | "
        f"{stats['irr']['mean_cohen_kappa']} | {stats['irr']['krippendorff_alpha']} |",
        f"| Complete-case judges | {complete['n_records']} | "
        f"{complete['overall']['baseline_mean_damr']:.2f} | {complete['overall']['rar_mean_damr']:.2f} | "
        f"{complete['irr']['mean_cohen_kappa']} | {complete['irr']['krippendorff_alpha']} |",
        f"| Exclude repeated qid | {deduped['n_records']} | "
        f"{deduped['overall']['baseline_mean_damr']:.2f} | {deduped['overall']['rar_mean_damr']:.2f} | "
        f"{stats['irr']['mean_cohen_kappa']} | {stats['irr']['krippendorff_alpha']} |",
        "",
        "---",
        f"*Generated deterministically by `amxfl.evaluation` v{ANALYSIS_VERSION}.*",
    ]
    return "\n".join(lines) + "\n"


def _artifact16_v3(equity: Mapping[str, Any]) -> str:
    lines = [
        "# Artifact 16 v3 - Simulated Stress-Test for Group Equity Moderation",
        "",
        "## Method",
        "",
        f"- Synthetic groups: {equity['n_groups']} (seed={equity['seed']}, "
        f"group seeds={equity['group_seed_base']}+).",
        f"- Metric: `{equity['metric']}`; threshold={equity['threshold']}.",
        "- All roster participants remain in the denominator, including zero-token participants.",
        "- Tutor turns are excluded from learner participation.",
        "- **This is a synthetic mechanism stress-test only.** The invited learner's reply "
        "is stipulated, not observed human behavior.",
        "- Judge-label re-judging in v3 does not affect this label-independent analysis.",
        "",
        "## Results",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Groups | {equity['n_groups']} |",
        f"| Groups triggering equity moderation | {equity['n_intervened']} |",
        f"| H_norm before mean (SD) | {equity['h_before_mean']:.4f} ({equity['h_before_sd']:.4f}) |",
        f"| H_norm after mean (SD) | {equity['h_after_mean']:.4f} ({equity['h_after_sd']:.4f}) |",
        f"| Mean delta | {equity['mean_delta']:+.4f} |",
        f"| Groups improved | {equity['n_improved']}/{equity['n_groups']} |",
        "",
        "## Method changes from v1",
        "",
    ]
    lines.extend(f"- {change}" for change in equity["method_changes_from_v1"])
    lines += [
        "",
        "---",
        f"*Generated deterministically by `amxfl.evaluation` v{ANALYSIS_VERSION}; "
        f"metric `{TOKEN_EQUITY_METRIC_VERSION}`.*",
    ]
    return "\n".join(lines) + "\n"


def _artifact17_v3(latency: Mapping[str, Any]) -> str:
    lines = [
        "# Artifact 17 v3 - Latency Summary",
        "",
        "## Primary analysis (no post-hoc exclusion)",
        "",
        f"All records in the frozen response snapshot (n={latency['primary']['n_records']}) "
        "are included. Latency is reported in milliseconds. Judge-label re-judging in "
        "v3 does not affect this label-independent analysis.",
        "",
        "| Stage | Mean | Median | SD | Min | P90 | P95 | Max |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for stage in STAGES:
        item = latency["primary"]["stages"][stage]
        lines.append(
            f"| {stage} | {item['mean']:.1f} | {item['median']:.1f} | "
            f"{item['sd']:.1f} | {item['min']:.1f} | {item['p90']:.1f} | "
            f"{item['p95']:.1f} | {item['max']:.1f} |"
        )
    sensitivity = latency["sensitivity_legacy_threshold"]
    lines += [
        "",
        "## Sensitivity: legacy <=3000 ms clean subset",
        "",
        f"The legacy filter retains only n={sensitivity['n_records']} records; it is "
        "reported transparently as a sensitivity subset, not the primary estimate.",
        "",
        "| Stage | n | Mean | Median | SD |",
        "|---|---:|---:|---:|---:|",
    ]
    for stage in STAGES:
        if stage not in sensitivity["stages"]:
            continue
        item = sensitivity["stages"][stage]
        lines.append(
            f"| {stage} | {item['n_values']} | {item['mean']:.1f} | "
            f"{item['median']:.1f} | {item['sd']:.1f} |"
        )
    lines += [
        "",
        "## Cost",
        "",
        f"Status: `{latency['cost']['status']}` - {latency['cost']['note']}",
        "",
        "---",
        f"*Generated deterministically by `amxfl.evaluation` v{ANALYSIS_VERSION}.*",
    ]
    return "\n".join(lines) + "\n"


def _provenance_md(
    capture: Mapping[str, Any],
    capture_sha256: str,
    applied_calls: Sequence[Mapping[str, Any]],
) -> str:
    lines = [
        "# v3 Re-judge Supplement Provenance",
        "",
        "This directory records the one-time external judge capture used to fill the "
        "24 originally missing baseline judge cells in `benchmarks/v1/responses/"
        "benchmark_responses.json` (source records 24 and 41).",
        "",
        "## Capture metadata",
        "",
        f"- Capture file: `{CAPTURE_RELATIVE_PATH}` (sha256 `{capture_sha256}`).",
        f"- Re-judge version: `{capture.get('rejudge_version')}`.",
        f"- Capture date: {capture.get('capture_date')}.",
        f"- Endpoint: `{capture.get('api_endpoint')}`.",
        f"- Prompt version: `{capture.get('judge_prompt_version')}` "
        f"(system prompt sha256 `{capture.get('judge_prompt_sha256')}`).",
        f"- Parameters: `{json.dumps(capture.get('parameters'), sort_keys=True)}`.",
        "- The system prompt and user-message template are reconstructed exactly from "
        "`legacy/scripts/run_benchmark.py`.",
        "",
        "## Cells filled",
        "",
        "| Source index | qid | Side | Judge model | Call id | Response id | Reasoning tokens | Parsed labels |",
        "|---:|---|---|---|---|---|---:|---|",
    ]
    for call in applied_calls:
        labels = json.dumps(call["parsed_labels"], sort_keys=True)
        lines.append(
            f"| {call['source_record_index']} | {call['qid']} | {call['side']} | "
            f"`{call['judge_model']}` | `{call['call_id']}` | "
            f"`{call['response_id']}` | {call['reasoning_tokens']} | `{labels}` |"
        )
    lines += [
        "",
        "## Validation and secret handling",
        "",
        "- Exactly the originally missing judge groups are covered; no existing label "
        "is overwritten.",
        "- Each raw response finished with `finish_reason=stop`, parsed as a JSON object "
        "with exactly the eight MRBench dimension keys, and matched the allowed label "
        "set for every dimension.",
        "- Request hashes, response hashes, prompt reconstruction, and v1 response text "
        "are verified by `amxfl.evaluation.benchmark_v3` before outputs are written.",
        "- No API key, bearer token, or authorization header is stored in the capture, "
        "derived outputs, or logs. The live runner reads the key from an environment "
        "variable or a caller-supplied file.",
        "",
        "## Limitations",
        "",
        "- The legacy `max_tokens=1200` setting truncated current gpt-oss reasoning "
        "output in preflight (`finish_reason=length`). The re-judge preserved the legacy "
        "prompt, temperature=0.0, endpoint, and model IDs, but raised max_tokens=4096 "
        "and recorded seed=0 so a complete JSON answer could be produced.",
        "- Hosted reasoning models are not strictly deterministic; repeated live calls "
        "with identical parameters can yield different labels. The v3 statistics "
        "condition on the single saved capture and are deterministic given that file.",
        "- Re-running the live capture requires a new Groq key and will overwrite this "
        "supplement only if explicitly invoked; derived outputs must then be regenerated.",
        "",
        "## Commands",
        "",
        "```bash",
        "# Regenerate deterministic v3 derived outputs from frozen v1 + this capture",
        "PYTHONPATH=src python -m amxfl.evaluation --version 3",
        "```",
        "",
        "- Live re-capture (only if intentionally re-judging; requires key):",
        "",
        "```bash",
        "PYTHONPATH=src python -m amxfl.evaluation.rejudge_v3 \\",
        "  --v1 benchmarks/v1 \\",
        "  --output benchmarks/v3/rejudge/raw_judge_responses_v3.json \\",
        "  --key-file /path/to/key",
        "```",
        "",
    ]
    return "\n".join(lines) + "\n"


def _readme_v3() -> str:
    return "\n".join(
        [
            "# Versioned evaluation/statistics v3",
            "",
            "This directory is generated deterministically by `amxfl.evaluation` from "
            "the frozen `benchmarks/v1/` snapshot read-only plus the saved v3 re-judge "
            "capture `rejudge/raw_judge_responses_v3.json`. It does not modify "
            "`benchmarks/v1/` or `benchmarks/v2/`.",
            "",
            "## Why v3 exists",
            "",
            "v2 disclosed 24 missing judge cells in baseline responses at source indices "
            "24 and 41. v3 fills only those originally missing cells from validated "
            "Groq judge responses using the legacy MRBench judge prompt semantics, then "
            "recomputes the v2 statistics, reliability, sensitivity analyses, and "
            "artifacts. Latency and synthetic equity analyses are label-independent and "
            "are carried forward unchanged in substance (recomputed with v3 versioning).",
            "",
            "## Regenerate",
            "",
            "```bash",
            "PYTHONPATH=src python -m amxfl.evaluation --version 3",
            "```",
            "",
            "The live API capture is not run by regeneration; it is a preserved input. "
            "Regeneration validates the capture and fails closed on any mismatch.",
            "",
            "## Contents",
            "",
            "- `rejudge/raw_judge_responses_v3.json` - preserved raw responses, parsed labels, prompt hashes, request/response hashes, and parameters (no secrets).",
            "- `rejudge/PROVENANCE.md` - human-readable capture provenance and limitations.",
            "- `datasets/mrbench_sample_v3.json` - v1 sample rows with canonical `instance_id` and v3 schema version.",
            "- `responses/benchmark_responses_v3.json` - normalized per-judge labels with rejudged cells filled.",
            "- `results/stats_summary_v3.json` - DAMR, Wilson CIs, exact McNemar tests, IRR, re-judge provenance, and sensitivity analyses.",
            "- `results/latency_summary_v3.json` - all-record primary latency plus disclosed legacy-threshold sensitivity.",
            "- `results/equity_stress_summary_v3.json` - synthetic equity stress-test using metric v2.",
            "- `artifacts/` - human-readable v3 reports 14-17.",
            "- `MANIFEST.json` and `SHA256SUMS` - deterministic output manifest/checksums.",
            "",
            "## Key analysis policies",
            "",
            "- Empty judge labels are treated as missing (`None`), never as a category; v3 fills only the originally missing cells and overwrites none.",
            "- Consensus uses available non-missing judges; ties/zero-label cells are explicitly excluded and single-judge cells are flagged.",
            "- Re-judge provenance is preserved and validated before any derived output is written.",
            "- Hosted reasoning models are not strictly deterministic; v3 conditions on the saved capture and discloses this limitation.",
            "- Primary latency uses all records without post-hoc threshold exclusion; the legacy 3000 ms subset is sensitivity only.",
            "- Equity metric v2 includes zero-token roster participants in the denominator and excludes tutor turns.",
            "- Results are deterministic given the saved capture; no new timestamps are embedded by regeneration.",
        ]
    ) + "\n"


def run_evaluation_v3(
    input_root: Path | str | None = None,
    output_root: Path | str | None = None,
    rejudge_input_path: Path | str | None = None,
) -> dict[str, Any]:
    """Generate the deterministic v3 evaluation tree and return key outputs."""
    repo_root = Path(__file__).resolve().parents[3]
    input_path = (
        Path(input_root) if input_root is not None else repo_root / "benchmarks" / "v1"
    )
    output_path = (
        Path(output_root) if output_root is not None else repo_root / "benchmarks" / "v3"
    )
    rejudge_path = (
        Path(rejudge_input_path)
        if rejudge_input_path is not None
        else repo_root / "benchmarks" / "v3" / "rejudge" / "raw_judge_responses_v3.json"
    )

    capture_bytes = rejudge_path.read_bytes()
    capture = json.loads(capture_bytes.decode("utf-8"))
    validated_calls = validate_rejudge_capture(capture, input_path)
    capture_sha256 = _sha256_bytes(capture_bytes)

    sample_items = _load_json(input_path / "datasets" / "mrbench_sample.json")
    raw_records = _load_json(input_path / "responses" / "benchmark_responses.json")
    source_files = _source_files_v3(input_path, capture_bytes)

    modified_records, applied_calls = _apply_rejudge(raw_records, validated_calls)
    sample_v3 = _build_sample_v3(sample_items)
    responses_v3 = _build_responses_v3(modified_records, applied_calls)
    normalized_records = responses_v3["records"]

    stats = v2._stats_summary(normalized_records, source_files=source_files)
    stats["schema_version"] = SCHEMA_VERSION
    stats["analysis_version"] = ANALYSIS_VERSION
    stats["missing_label_policy"] = {
        **stats["missing_label_policy"],
        "id": "available_judge_consensus_no_imputation_v1_with_v3_rejudge_supplement",
        "rejudge_supplement": (
            "only originally missing v1 judge cells filled from validated v3 "
            "capture; no existing label overwritten"
        ),
        "imputation": (
            "none; no statistical imputation; originally missing cells filled only "
            "from preserved external re-judge capture"
        ),
    }
    if stats["judge_label_summary"]["missing_judge_cells"] != 0:
        raise ValueError(
            "v3 re-judge did not eliminate all missing judge cells: "
            f"{stats['judge_label_summary']['missing_judge_cells']} remain"
        )
    if stats["judge_label_summary"]["affected_records"]:
        raise ValueError("v3 re-judge left affected records with missing cells")
    stats["rejudge_provenance"] = _rejudge_provenance(
        capture, capture_sha256, applied_calls, stats
    )

    latency = v2._latency_summary(normalized_records)
    latency["schema_version"] = SCHEMA_VERSION
    latency["analysis_version"] = ANALYSIS_VERSION
    latency["label_independent"] = True
    latency["note"] = (
        "RAR latency is unchanged by judge-label re-judging; recomputed from the "
        "same frozen v1 response records."
    )

    equity = v2._equity_summary(input_path)
    equity["schema_version"] = SCHEMA_VERSION
    equity["analysis_version"] = ANALYSIS_VERSION
    equity["label_independent"] = True
    equity["note"] = (
        "Synthetic equity stress-test does not depend on judge labels; recomputed "
        "from frozen v1 inputs with metric version 2.0.0."
    )

    files: dict[str, str] = {
        "README.md": _readme_v3(),
        PROVENANCE_RELATIVE_PATH: _provenance_md(
            capture, capture_sha256, applied_calls
        ),
        CAPTURE_RELATIVE_PATH: capture_bytes.decode("utf-8"),
        "datasets/mrbench_sample_v3.json": _json_text(
            {
                "schema_version": SCHEMA_VERSION,
                "record_count": len(sample_v3),
                "unique_instance_count": len(
                    {item["instance_id"] for item in sample_v3}
                ),
                "unique_problem_qid_count": len(
                    {str(item["qid"]) for item in sample_v3}
                ),
                "records": sample_v3,
            }
        ),
        "responses/benchmark_responses_v3.json": _json_text(responses_v3),
        "results/stats_summary_v3.json": _json_text(stats),
        "results/latency_summary_v3.json": _json_text(latency),
        "results/equity_stress_summary_v3.json": _json_text(equity),
        "artifacts/14-benchmark-results-v3.md": _artifact14_v3(stats),
        "artifacts/15-statistics-v3.md": _artifact15_v3(stats),
        "artifacts/16-multiparty-equity-v3.md": _artifact16_v3(equity),
        "artifacts/17-latency-v3.md": _artifact17_v3(latency),
    }
    for relative, content in files.items():
        _write_text(output_path / relative, content)

    manifest_files = {
        relative: _sha256_bytes(content.encode("utf-8"))
        for relative, content in sorted(files.items())
    }
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "analysis_version": ANALYSIS_VERSION,
        "metric_versions": {
            "equity_turn_metric": "equity_metric@2.0.0",
            "equity_token_metric": TOKEN_EQUITY_METRIC_VERSION,
        },
        "source_snapshot": "benchmarks/v1",
        "source_files_sha256": dict(source_files),
        "rejudge_supplement": {
            "version": REJUDGE_VERSION,
            "file": "benchmarks/v3/rejudge/raw_judge_responses_v3.json",
            "sha256": capture_sha256,
            "n_calls": len(applied_calls),
            "n_label_cells_filled": sum(
                int(call["cells_filled"]) for call in applied_calls
            ),
            "source_record_indices": sorted(
                {int(call["source_record_index"]) for call in applied_calls}
            ),
            "judge_models": sorted(
                {str(call["judge_model"]) for call in applied_calls}
            ),
        },
        "generated_files": manifest_files,
    }
    _write_text(output_path / "MANIFEST.json", _json_text(manifest))
    checksum_entries = {
        **manifest_files,
        "MANIFEST.json": _sha256_bytes(_json_text(manifest).encode("utf-8")),
    }
    checksum_lines = [
        f"{checksum_entries[relative]}  {relative}"
        for relative in sorted(checksum_entries)
    ]
    _write_text(
        output_path / "SHA256SUMS", "\n".join(checksum_lines) + "\n"
    )

    return {
        "stats": stats,
        "latency": latency,
        "equity": equity,
        "responses": responses_v3,
        "sample": sample_v3,
        "manifest": manifest,
        "rejudge": capture,
        "applied_calls": applied_calls,
    }


__all__ = [
    "ANALYSIS_VERSION",
    "CAPTURE_RELATIVE_PATH",
    "DIMENSIONS",
    "JUDGES",
    "PROVENANCE_RELATIVE_PATH",
    "run_evaluation_v3",
]
