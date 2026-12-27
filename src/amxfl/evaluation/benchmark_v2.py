"""Versioned evaluation/statistics pipeline v2.

Reads the frozen v1 snapshot read-only and writes a new deterministic v2 tree
under ``benchmarks/v2/``. No v1 file is modified.
"""
from __future__ import annotations

import hashlib
import itertools
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from amxfl.evaluation.equity_v2 import (
    TOKEN_EQUITY_METRIC_VERSION,
    run_equity_stress_v2,
)
from amxfl.evaluation.statistics import (
    aggregate_numeric,
    cohen_kappa,
    krippendorff_alpha_nominal,
    mcnemar_exact,
    wilson_interval,
)

ANALYSIS_VERSION = "2.0.0"
SCHEMA_VERSION = "2.0.0"
LEGACY_LATENCY_THRESHOLD_MS = 3000.0

DIMENSIONS = [
    "mistake_identification",
    "mistake_location",
    "revealing_of_the_answer",
    "providing_guidance",
    "actionability",
    "coherence",
    "tutor_tone",
    "human_likeness",
]
DESIRED = {
    "mistake_identification": "yes",
    "mistake_location": "yes",
    "revealing_of_the_answer": "no",
    "providing_guidance": "yes",
    "actionability": "yes",
    "coherence": "yes",
    "tutor_tone": "encouraging",
    "human_likeness": "yes",
}
DIM_LABEL = {
    "mistake_identification": "Mistake identification",
    "mistake_location": "Mistake location",
    "revealing_of_the_answer": "Not revealing answer",
    "providing_guidance": "Providing guidance",
    "actionability": "Actionability",
    "coherence": "Coherence",
    "tutor_tone": "Encouraging tone",
    "human_likeness": "Human-likeness",
}
JUDGES = (
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
)
STAGES = ("plan", "retrieve", "reason", "reflect", "total")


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


def _digest(value: Any) -> str:
    return _sha256_bytes(_canonical_json(value).encode("utf-8"))


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _json_text(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_json(path: Path, value: Any) -> None:
    _write_text(path, _json_text(value))


def _source_files(input_root: Path) -> dict[str, str]:
    relative_paths = (
        "datasets/mrbench_sample.json",
        "responses/benchmark_responses.json",
        "results/multiparty_results.json",
        "results/latency_results.json",
        "results/stats_summary.json",
        "SHA256SUMS",
    )
    return {
        relative: _sha256_file(input_root / relative)
        for relative in relative_paths
        if (input_root / relative).is_file()
    }


def _build_sample_v2(sample_items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    for index, item in enumerate(sample_items):
        qid = str(item["qid"])
        fingerprint = _digest(
            {
                "qid": qid,
                "item": {
                    key: value
                    for key, value in item.items()
                    if key != "qid"
                },
            }
        )[:12]
        base = f"md:{qid}:{fingerprint}"
        instance_id = base
        suffix = 2
        while instance_id in seen:
            instance_id = f"{base}-{suffix}"
            suffix += 1
        seen.add(instance_id)
        entry = dict(item)
        entry["schema_version"] = SCHEMA_VERSION
        entry["instance_id"] = instance_id
        entry["source_row_index"] = index
        output.append(entry)
    return output


def _normalize_label(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text.lower() in {"none", "null", "nan"}:
        return None
    return text


def _normalize_side(side: Mapping[str, Any]) -> dict[str, Any]:
    raw_by_judge = side.get("labels_by_judge") or {}
    judge_ids = sorted(set(JUDGES) | set(raw_by_judge.keys()))
    labels_by_judge: dict[str, dict[str, str | None]] = {}
    missing_judge_ids: list[str] = []
    incomplete_judge_ids: list[str] = []
    available_judge_ids: list[str] = []
    missing_label_cells = 0
    for judge in judge_ids:
        raw_labels = raw_by_judge.get(judge) or {}
        normalized: dict[str, str | None] = {}
        judge_missing = 0
        for dimension in DIMENSIONS:
            label = _normalize_label(raw_labels.get(dimension))
            normalized[dimension] = label
            if label is None:
                judge_missing += 1
        labels_by_judge[judge] = normalized
        missing_label_cells += judge_missing
        if judge_missing == len(DIMENSIONS):
            missing_judge_ids.append(judge)
        elif judge_missing > 0:
            incomplete_judge_ids.append(judge)
        if judge_missing < len(DIMENSIONS):
            available_judge_ids.append(judge)

    consensus_labels: dict[str, str | None] = {}
    consensus_status: dict[str, str] = {}
    consensus_vote_counts: dict[str, int] = {}
    for dimension in DIMENSIONS:
        votes = [
            labels_by_judge[judge][dimension]
            for judge in judge_ids
            if labels_by_judge[judge][dimension] is not None
        ]
        consensus_vote_counts[dimension] = len(votes)
        if not votes:
            consensus_labels[dimension] = None
            consensus_status[dimension] = "no_labels"
            continue
        counts = Counter(votes)
        maximum = max(counts.values())
        winners = sorted(
            label for label, count in counts.items() if count == maximum
        )
        if len(winners) != 1:
            consensus_labels[dimension] = None
            consensus_status[dimension] = "tie"
        elif len(votes) == 1:
            consensus_labels[dimension] = winners[0]
            consensus_status[dimension] = "single_judge"
        elif maximum > len(votes) / 2:
            consensus_labels[dimension] = winners[0]
            consensus_status[dimension] = "majority"
        else:
            consensus_labels[dimension] = winners[0]
            consensus_status[dimension] = "plurality"

    normalized_side: dict[str, Any] = {
        "response": side.get("response"),
        "labels_by_judge": labels_by_judge,
        "consensus_labels": consensus_labels,
        "consensus_status": consensus_status,
        "consensus_vote_counts": consensus_vote_counts,
        "available_judge_ids": available_judge_ids,
        "missing_judge_ids": missing_judge_ids,
        "incomplete_judge_ids": incomplete_judge_ids,
        "missing_label_cells": missing_label_cells,
    }
    for key in ("goal", "latency_ms"):
        if key in side:
            normalized_side[key] = side[key]
    return normalized_side


def _build_responses_v2(
    records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        qid = str(record["qid"])
        baseline = record.get("baseline") or {}
        rar = record.get("rar") or {}
        fingerprint = _digest(
            {
                "qid": qid,
                "rar_response": rar.get("response"),
                "baseline_response": baseline.get("response"),
            }
        )[:12]
        base = f"md:{qid}:{fingerprint}"
        instance_id = base
        suffix = 2
        while instance_id in seen:
            instance_id = f"{base}-{suffix}"
            suffix += 1
        seen.add(instance_id)
        output.append(
            {
                "schema_version": SCHEMA_VERSION,
                "instance_id": instance_id,
                "source_record_index": index,
                "qid": qid,
                "baseline": _normalize_side(baseline),
                "rar": _normalize_side(rar),
            }
        )
    qids = [record["qid"] for record in output]
    qid_counts = Counter(qids)
    return {
        "schema_version": SCHEMA_VERSION,
        "record_count": len(output),
        "unique_instance_count": len({r["instance_id"] for r in output}),
        "unique_problem_qid_count": len(set(qids)),
        "duplicate_problem_qids": {
            qid: count for qid, count in sorted(qid_counts.items()) if count > 1
        },
        "records": output,
    }


def _label_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    total_cells = len(records) * 2 * len(DIMENSIONS) * len(JUDGES)
    missing_cells = 0
    per_judge = {
        judge: {"total_cells": 0, "missing_cells": 0} for judge in JUDGES
    }
    status_counts: Counter[str] = Counter()
    affected_records: list[dict[str, Any]] = []
    for record in records:
        for side_name in ("baseline", "rar"):
            side = record[side_name]
            side_missing = int(side.get("missing_label_cells", 0))
            missing_cells += side_missing
            for judge in JUDGES:
                labels = side.get("labels_by_judge", {}).get(judge, {})
                per_judge[judge]["total_cells"] += len(DIMENSIONS)
                judge_missing = sum(
                    1 for dimension in DIMENSIONS if labels.get(dimension) is None
                )
                per_judge[judge]["missing_cells"] += judge_missing
            for status in side.get("consensus_status", {}).values():
                status_counts[status] += 1
            if side_missing:
                affected_records.append(
                    {
                        "instance_id": record["instance_id"],
                        "source_record_index": record["source_record_index"],
                        "side": side_name,
                        "missing_label_cells": side_missing,
                        "missing_judge_ids": list(side.get("missing_judge_ids", ())),
                        "incomplete_judge_ids": list(
                            side.get("incomplete_judge_ids", ())
                        ),
                    }
                )
    for judge in JUDGES:
        cells = per_judge[judge]["total_cells"]
        per_judge[judge]["missing_fraction"] = (
            round(per_judge[judge]["missing_cells"] / cells, 6) if cells else 0.0
        )
    return {
        "total_judge_cells": total_cells,
        "missing_judge_cells": missing_cells,
        "missing_fraction": round(missing_cells / total_cells, 6) if total_cells else 0.0,
        "per_judge": per_judge,
        "consensus_status_counts": dict(sorted(status_counts.items())),
        "affected_records": affected_records,
    }


def _outcome(side: Mapping[str, Any], dimension: str) -> int | None:
    label = side.get("consensus_labels", {}).get(dimension)
    if label is None:
        return None
    return 1 if label == DESIRED[dimension] else 0


def _dimension_stats(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    dimensions: dict[str, Any] = {}
    for dimension in DIMENSIONS:
        paired: list[tuple[str, int, int]] = []
        excluded: list[str] = []
        for record in records:
            baseline = _outcome(record["baseline"], dimension)
            rar = _outcome(record["rar"], dimension)
            if baseline is None or rar is None:
                excluded.append(record["instance_id"])
                continue
            paired.append((record["instance_id"], baseline, rar))
        n_paired = len(paired)
        baseline_successes = sum(item[1] for item in paired)
        rar_successes = sum(item[2] for item in paired)
        baseline_rate = baseline_successes / n_paired if n_paired else 0.0
        rar_rate = rar_successes / n_paired if n_paired else 0.0
        baseline_ci = wilson_interval(baseline_successes, n_paired)
        rar_ci = wilson_interval(rar_successes, n_paired)
        baseline_only = sum(
            1 for _, baseline, rar in paired if baseline == 1 and rar == 0
        )
        rar_only = sum(
            1 for _, baseline, rar in paired if baseline == 0 and rar == 1
        )
        p_value = mcnemar_exact(baseline_only, rar_only)
        dimensions[dimension] = {
            "n_paired": n_paired,
            "excluded_instance_ids": excluded,
            "baseline_successes": baseline_successes,
            "rar_successes": rar_successes,
            "base_damr": round(baseline_rate * 100.0, 2),
            "rar_damr": round(rar_rate * 100.0, 2),
            "base_ci": [
                round(baseline_ci[0] * 100.0, 2),
                round(baseline_ci[1] * 100.0, 2),
            ],
            "rar_ci": [
                round(rar_ci[0] * 100.0, 2),
                round(rar_ci[1] * 100.0, 2),
            ],
            "mcnemar_b": baseline_only,
            "mcnemar_c": rar_only,
            "p_value": p_value,
        }
    baseline_mean = sum(
        dimensions[dimension]["base_damr"] for dimension in DIMENSIONS
    ) / len(DIMENSIONS)
    rar_mean = sum(
        dimensions[dimension]["rar_damr"] for dimension in DIMENSIONS
    ) / len(DIMENSIONS)
    return {
        "dimensions": dimensions,
        "overall": {
            "baseline_mean_damr": round(baseline_mean, 2),
            "rar_mean_damr": round(rar_mean, 2),
            "n_dimensions": len(DIMENSIONS),
        },
    }


def _irr_stats(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    pairwise_entries: list[dict[str, Any]] = []
    pairwise_map: dict[str, float | None] = {}
    for judge_a, judge_b in itertools.combinations(JUDGES, 2):
        per_dimension: dict[str, dict[str, Any]] = {}
        kappas: list[float] = []
        valid_pairs_total = 0
        for dimension in DIMENSIONS:
            pairs: list[tuple[str | None, str | None]] = []
            for record in records:
                for side_name in ("baseline", "rar"):
                    labels = record[side_name]["labels_by_judge"]
                    a = labels.get(judge_a, {}).get(dimension)
                    b = labels.get(judge_b, {}).get(dimension)
                    pairs.append((a, b))
            kappa = cohen_kappa(pairs)
            valid_count = sum(
                1 for a, b in pairs if a is not None and b is not None
            )
            valid_pairs_total += valid_count
            per_dimension[dimension] = {
                "kappa": round(kappa, 4) if kappa is not None else None,
                "n_valid_pairs": valid_count,
            }
            if kappa is not None:
                kappas.append(kappa)
        mean_kappa = (
            round(sum(kappas) / len(kappas), 4) if kappas else None
        )
        label = (
            f"{judge_a.split('/')[-1]} vs {judge_b.split('/')[-1]}"
        )
        pairwise_map[label] = mean_kappa
        pairwise_entries.append(
            {
                "judge_a": judge_a,
                "judge_b": judge_b,
                "label": label,
                "mean_kappa": mean_kappa,
                "n_valid_pairs_total": valid_pairs_total,
                "per_dimension": per_dimension,
            }
        )

    units: list[tuple[str | None, ...]] = []
    for record in records:
        for side_name in ("baseline", "rar"):
            labels = record[side_name]["labels_by_judge"]
            for dimension in DIMENSIONS:
                units.append(
                    tuple(
                        labels.get(judge, {}).get(dimension) for judge in JUDGES
                    )
                )
    alpha, units_used = krippendorff_alpha_nominal(units)
    available_means = [
        entry["mean_kappa"]
        for entry in pairwise_entries
        if entry["mean_kappa"] is not None
    ]
    return {
        "cohen_kappa_pairwise": pairwise_map,
        "pairwise": pairwise_entries,
        "mean_cohen_kappa": (
            round(sum(available_means) / len(available_means), 4)
            if available_means
            else None
        ),
        "krippendorff_alpha": round(alpha, 4) if alpha is not None else None,
        "krippendorff_units_used": units_used,
        "krippendorff_units_skipped": len(units) - units_used,
    }


def _is_complete_record(record: Mapping[str, Any]) -> bool:
    for side_name in ("baseline", "rar"):
        side = record[side_name]
        if side.get("missing_label_cells", 0) != 0:
            return False
        for judge in JUDGES:
            labels = side.get("labels_by_judge", {}).get(judge, {})
            if any(labels.get(dimension) is None for dimension in DIMENSIONS):
                return False
    return True


def _exclude_repeated_qids(
    records: Sequence[Mapping[str, Any]],
) -> tuple[list[Mapping[str, Any]], list[str]]:
    seen: set[str] = set()
    kept: list[Mapping[str, Any]] = []
    dropped: list[str] = []
    for record in records:
        if record["qid"] in seen:
            dropped.append(record["instance_id"])
        else:
            seen.add(record["qid"])
            kept.append(record)
    return kept, dropped


def _stats_summary(
    records: Sequence[Mapping[str, Any]],
    *,
    source_files: Mapping[str, str],
) -> dict[str, Any]:
    primary = _dimension_stats(records)
    irr = _irr_stats(records)

    complete_records = [
        record for record in records if _is_complete_record(record)
    ]
    incomplete_ids = [
        record["instance_id"]
        for record in records
        if not _is_complete_record(record)
    ]
    complete_stats = _dimension_stats(complete_records)
    complete_irr = _irr_stats(complete_records)

    deduped_records, dropped_ids = _exclude_repeated_qids(records)
    deduped_stats = _dimension_stats(deduped_records)

    return {
        "schema_version": SCHEMA_VERSION,
        "analysis_version": ANALYSIS_VERSION,
        "source_files": dict(source_files),
        "dimension_order": list(DIMENSIONS),
        "desired_labels": dict(DESIRED),
        "missing_label_policy": {
            "id": "available_judge_consensus_no_imputation_v1",
            "empty_labels": "treated_as_missing_never_as_category",
            "primary_consensus": (
                "unique majority/plurality among available non-missing judge labels; "
                "ties and zero-label cells are explicit None/excluded"
            ),
            "single_judge": "explicitly flagged as single_judge, not called consensus",
            "irr": "missing judge cells skipped pairwise; never counted as a label category",
            "imputation": "none",
        },
        "n_records": len(records),
        "n_unique_instances": len({record["instance_id"] for record in records}),
        "n_unique_qids": len({record["qid"] for record in records}),
        "duplicate_qids": {
            qid: sum(1 for record in records if record["qid"] == qid)
            for qid in sorted({record["qid"] for record in records})
            if sum(1 for record in records if record["qid"] == qid) > 1
        },
        "judge_label_summary": _label_summary(records),
        "dimensions": primary["dimensions"],
        "overall": primary["overall"],
        "irr": irr,
        "sensitivity": {
            "complete_case_records": {
                "selection_policy": "records_with_complete_24_judge_labels_both_sides",
                "n_records": len(complete_records),
                "excluded_instance_ids": incomplete_ids,
                "dimensions": complete_stats["dimensions"],
                "overall": complete_stats["overall"],
                "irr": complete_irr,
            },
            "exclude_repeated_qid_keep_first": {
                "selection_policy": "first_record_per_problem_qid_in_source_order",
                "n_records": len(deduped_records),
                "dropped_instance_ids": dropped_ids,
                "dimensions": deduped_stats["dimensions"],
                "overall": deduped_stats["overall"],
            },
        },
    }


def _latency_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    stage_values: dict[str, list[float]] = {stage: [] for stage in STAGES}
    for record in records:
        latency = record.get("rar", {}).get("latency_ms") or {}
        for stage in STAGES:
            if stage in latency:
                stage_values[stage].append(float(latency[stage]))
    primary_n = len(records)
    primary_stages = {
        stage: {
            **aggregate_numeric(stage_values[stage]),
            "n_values": len(stage_values[stage]),
        }
        for stage in STAGES
    }
    clean_records: list[dict[str, Any]] = []
    for record in records:
        latency = record.get("rar", {}).get("latency_ms") or {}
        if all(
            float(latency.get(stage, float("inf")))
            <= LEGACY_LATENCY_THRESHOLD_MS
            for stage in ("plan", "reason", "reflect")
        ):
            clean_records.append(record)
    clean_values: dict[str, list[float]] = {stage: [] for stage in STAGES}
    for record in clean_records:
        latency = record["rar"]["latency_ms"]
        for stage in STAGES:
            clean_values[stage].append(float(latency[stage]))
    return {
        "schema_version": SCHEMA_VERSION,
        "analysis_version": ANALYSIS_VERSION,
        "unit": "milliseconds",
        "primary": {
            "selection_policy": "all_records_no_post_hoc_exclusion",
            "n_records": primary_n,
            "stages": primary_stages,
        },
        "sensitivity_legacy_threshold": {
            "selection_policy": (
                "legacy_subset_plan_reason_reflect_each_le_3000ms_disclosed_as_sensitivity_only"
            ),
            "threshold_ms": LEGACY_LATENCY_THRESHOLD_MS,
            "n_records": len(clean_records),
            "source_record_indices": [
                record["source_record_index"] for record in clean_records
            ],
            "stages": {
                stage: {
                    **aggregate_numeric(clean_values[stage]),
                    "n_values": len(clean_values[stage]),
                }
                for stage in STAGES
                if clean_values[stage]
            },
        },
        "outlier_counts_above_3000ms": {
            stage: sum(
                1
                for value in stage_values[stage]
                if value > LEGACY_LATENCY_THRESHOLD_MS
            )
            for stage in STAGES
        },
        "cost": {
            "status": "not_available_in_v1_records",
            "note": (
                "v1 response records contain no token-usage or cost fields; "
                "cost is not estimated or fabricated."
            ),
        },
    }


def _equity_summary(input_root: Path) -> dict[str, Any]:
    summary = run_equity_stress_v2()
    summary["method_changes_from_v1"] = [
        "all roster participants remain in denominator including zero-token contributors",
        "tutor/system turns excluded from learner participation",
        "explicit metric version recorded",
        "v1 frozen results preserved untouched under benchmarks/v1",
    ]
    v1_path = input_root / "results" / "multiparty_results.json"
    if v1_path.is_file():
        v1 = _load_json(v1_path)
        summary["v1_reference"] = {
            key: v1.get(key)
            for key in (
                "n_groups",
                "n_intervened",
                "h_before_mean",
                "h_before_sd",
                "h_after_mean",
                "h_after_sd",
                "mean_delta",
                "n_improved",
                "threshold",
                "metric",
            )
        }
    else:
        summary["v1_reference"] = {"status": "unavailable"}
    summary["schema_version"] = SCHEMA_VERSION
    return summary


def _format_p(value: float) -> str:
    if value < 0.001:
        return "<0.001"
    return f"{value:.3f}"


def _artifact14(stats: Mapping[str, Any]) -> str:
    lines = [
        "# Artifact 14 v2 - Benchmark Results (versioned recomputation)",
        "",
        f"Source records: **n={stats['n_records']}** dialogue entries from "
        f"**{stats['n_unique_qids']} unique MathDial problem IDs** "
        f"({stats['n_unique_instances']} canonical instance IDs).",
        "",
        "This v2 report is computed from the frozen v1 records read-only. "
        "It supersedes the stale n=2 v1 artifact 14 for reporting, while the v1 file "
        "remains frozen under `benchmarks/v1/`.",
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
        f"- Missing judge cells: **{stats['judge_label_summary']['missing_judge_cells']}** "
        f"of {stats['judge_label_summary']['total_judge_cells']} "
        f"({stats['judge_label_summary']['missing_fraction'] * 100:.3f}%).",
        "",
        "## Analysis policy",
        "",
        "Empty judge labels are treated as missing (`None`), never as a category. "
        "Consensus uses available non-missing judge labels; ties/zero-label cells are "
        "explicitly excluded per dimension. See `results/stats_summary_v2.json` for "
        "complete-case and repeated-problem sensitivity analyses.",
        "",
        "---",
        f"*Generated deterministically by `amxfl.evaluation` v{ANALYSIS_VERSION}.*",
    ]
    return "\n".join(lines) + "\n"


def _artifact15(stats: Mapping[str, Any]) -> str:
    lines = [
        "# Artifact 15 v2 - Statistical Analysis",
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
    complete = stats["sensitivity"]["complete_case_records"]
    deduped = stats["sensitivity"]["exclude_repeated_qid_keep_first"]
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


def _artifact16(equity: Mapping[str, Any]) -> str:
    lines = [
        "# Artifact 16 v2 - Simulated Stress-Test for Group Equity Moderation",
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


def _artifact17(latency: Mapping[str, Any]) -> str:
    lines = [
        "# Artifact 17 v2 - Latency Summary",
        "",
        "## Primary analysis (no post-hoc exclusion)",
        "",
        f"All records in the frozen response snapshot (n={latency['primary']['n_records']}) "
        "are included. Latency is reported in milliseconds.",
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


def _readme_v2() -> str:
    return "\n".join(
        [
            "# Versioned evaluation/statistics v2",
            "",
            "This directory is generated deterministically by `amxfl.evaluation` "
            "from the frozen `benchmarks/v1/` snapshot read-only. It does not "
            "overwrite or modify v1 datasets, responses, results, or artifacts.",
            "",
            "## Regenerate",
            "",
            "```bash",
            "PYTHONPATH=src python -m amxfl.evaluation",
            "```",
            "",
            "## Contents",
            "",
            "- `datasets/mrbench_sample_v2.json` - v1 sample rows with canonical `instance_id`.",
            "- `responses/benchmark_responses_v2.json` - normalized judge labels with explicit missing values and consensus status.",
            "- `results/stats_summary_v2.json` - DAMR, Wilson CIs, exact McNemar tests, IRR, missing-label disclosure, and sensitivity analyses.",
            "- `results/latency_summary_v2.json` - all-record primary latency summary plus disclosed legacy-threshold sensitivity.",
            "- `results/equity_stress_summary_v2.json` - synthetic equity stress-test using metric v2.",
            "- `artifacts/` - human-readable v2 reports 14-17.",
            "- `MANIFEST.json` and `SHA256SUMS` - deterministic output manifest/checksums.",
            "",
            "## Key analysis policies",
            "",
            "- Empty judge labels are missing (`None`), never a label category.",
            "- Consensus uses available non-missing judges; ties/zero-label cells are explicitly excluded and single-judge cells are flagged.",
            "- Primary latency uses all records without post-hoc threshold exclusion; the legacy 3000 ms subset is sensitivity only.",
            "- Equity metric v2 includes zero-token roster participants in the denominator and excludes tutor turns.",
            "- Results are deterministic; no timestamps are embedded in outputs.",
        ]
    ) + "\n"


def run_evaluation_v2(
    input_root: Path | str | None = None,
    output_root: Path | str | None = None,
) -> dict[str, Any]:
    """Generate the deterministic v2 evaluation tree and return the stats summary."""
    repo_root = Path(__file__).resolve().parents[3]
    input_path = Path(input_root) if input_root is not None else repo_root / "benchmarks" / "v1"
    output_path = Path(output_root) if output_root is not None else repo_root / "benchmarks" / "v2"

    sample_items = _load_json(input_path / "datasets" / "mrbench_sample.json")
    records = _load_json(input_path / "responses" / "benchmark_responses.json")
    source_files = _source_files(input_path)

    sample_v2 = _build_sample_v2(sample_items)
    responses_v2 = _build_responses_v2(records)
    normalized_records = responses_v2["records"]
    stats = _stats_summary(normalized_records, source_files=source_files)
    latency = _latency_summary(normalized_records)
    equity = _equity_summary(input_path)

    files: dict[str, str] = {
        "README.md": _readme_v2(),
        "datasets/mrbench_sample_v2.json": _json_text(
            {
                "schema_version": SCHEMA_VERSION,
                "record_count": len(sample_v2),
                "unique_instance_count": len(
                    {item["instance_id"] for item in sample_v2}
                ),
                "unique_problem_qid_count": len(
                    {str(item["qid"]) for item in sample_v2}
                ),
                "records": sample_v2,
            }
        ),
        "responses/benchmark_responses_v2.json": _json_text(responses_v2),
        "results/stats_summary_v2.json": _json_text(stats),
        "results/latency_summary_v2.json": _json_text(latency),
        "results/equity_stress_summary_v2.json": _json_text(equity),
        "artifacts/14-benchmark-results-v2.md": _artifact14(stats),
        "artifacts/15-statistics-v2.md": _artifact15(stats),
        "artifacts/16-multiparty-equity-v2.md": _artifact16(equity),
        "artifacts/17-latency-v2.md": _artifact17(latency),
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
        "generated_files": manifest_files,
    }
    _write_json(output_path / "MANIFEST.json", manifest)
    checksum_entries = {
        **manifest_files,
        "MANIFEST.json": _sha256_bytes(
            _json_text(manifest).encode("utf-8")
        ),
    }
    checksum_lines = [
        f"{checksum_entries[relative]}  {relative}"
        for relative in sorted(checksum_entries)
    ]
    _write_text(output_path / "SHA256SUMS", "\n".join(checksum_lines) + "\n")

    return {
        "stats": stats,
        "latency": latency,
        "equity": equity,
        "responses": responses_v2,
        "sample": sample_v2,
        "manifest": manifest,
    }


__all__ = [
    "ANALYSIS_VERSION",
    "DIMENSIONS",
    "JUDGES",
    "run_evaluation_v2",
]
