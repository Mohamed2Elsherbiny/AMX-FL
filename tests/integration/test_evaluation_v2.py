from __future__ import annotations

import hashlib
import json
from pathlib import Path

from amxfl.evaluation import DIMENSIONS, JUDGES, run_evaluation_v2
from amxfl.evaluation.benchmark_v2 import _normalize_side

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKED_IN_V2 = REPO_ROOT / "benchmarks" / "v2"


def test_generation_is_deterministic_and_matches_checked_in_v2(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"

    run_evaluation_v2(REPO_ROOT / "benchmarks" / "v1", first)
    run_evaluation_v2(REPO_ROOT / "benchmarks" / "v1", second)

    first_files = {
        path.relative_to(first): path.read_bytes()
        for path in first.rglob("*")
        if path.is_file()
    }
    second_files = {
        path.relative_to(second): path.read_bytes()
        for path in second.rglob("*")
        if path.is_file()
    }
    assert first_files == second_files
    assert first_files, "v2 generation produced no files"

    checked_in_files = {
        path.relative_to(CHECKED_IN_V2): path.read_bytes()
        for path in CHECKED_IN_V2.rglob("*")
        if path.is_file()
    }
    assert first_files.keys() == checked_in_files.keys()
    for relative, payload in first_files.items():
        assert payload == checked_in_files[relative], f"stale v2 output: {relative}"

    checksum_lines = (first / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(checksum_lines) == len(first_files) - 1
    for line in checksum_lines:
        expected, relative = line.split("  ", 1)
        actual = hashlib.sha256((first / relative).read_bytes()).hexdigest()
        assert actual == expected

    manifest = json.loads((first / "MANIFEST.json").read_text(encoding="utf-8"))
    for relative, expected in manifest["generated_files"].items():
        actual = hashlib.sha256((first / relative).read_bytes()).hexdigest()
        assert actual == expected


def test_v2_outputs_reconcile_counts_missing_labels_and_sensitivity() -> None:
    stats = json.loads(
        (CHECKED_IN_V2 / "results" / "stats_summary_v2.json").read_text(
            encoding="utf-8"
        )
    )
    assert stats["schema_version"] == "2.0.0"
    assert stats["analysis_version"] == "2.0.0"
    assert stats["n_records"] == 42
    assert stats["n_unique_instances"] == 42
    assert stats["n_unique_qids"] == 41
    assert stats["duplicate_qids"] == {"6000063": 2}
    assert stats["dimension_order"] == list(DIMENSIONS)

    missing = stats["judge_label_summary"]
    assert missing["total_judge_cells"] == 42 * 2 * 8 * 3
    assert missing["missing_judge_cells"] == 24
    assert missing["missing_fraction"] == round(24 / (42 * 2 * 8 * 3), 6)
    affected = missing["affected_records"]
    assert {entry["source_record_index"] for entry in affected} == {24, 41}
    assert all(entry["side"] == "baseline" for entry in affected)
    by_index = {entry["source_record_index"]: entry for entry in affected}
    assert by_index[24]["missing_judge_ids"] == ["openai/gpt-oss-20b"]
    assert by_index[24]["missing_label_cells"] == 8
    assert sorted(by_index[41]["missing_judge_ids"]) == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
    ]
    assert by_index[41]["missing_label_cells"] == 16
    assert missing["consensus_status_counts"]["tie"] == 4
    assert missing["consensus_status_counts"]["single_judge"] == 8
    assert "majority" in missing["consensus_status_counts"]

    responses = json.loads(
        (CHECKED_IN_V2 / "responses" / "benchmark_responses_v2.json").read_text(
            encoding="utf-8"
        )
    )
    assert responses["record_count"] == 42
    assert responses["unique_instance_count"] == 42
    assert responses["duplicate_problem_qids"] == {"6000063": 2}
    baseline_24 = responses["records"][24]["baseline"]
    assert baseline_24["missing_judge_ids"] == ["openai/gpt-oss-20b"]
    assert all(
        value is None for value in baseline_24["labels_by_judge"][JUDGES[1]].values()
    )
    assert baseline_24["response"] is not None
    for record in responses["records"]:
        assert record["schema_version"] == "2.0.0"
        assert record["instance_id"].startswith("md:")
    single = responses["records"][41]["baseline"]
    assert single["consensus_status"][DIMENSIONS[0]] == "single_judge"

    for dimension in DIMENSIONS:
        item = stats["dimensions"][dimension]
        assert item["n_paired"] <= 42
        assert 0.0 <= item["base_ci"][0] <= item["base_damr"] <= item["base_ci"][1] <= 100.0
        assert 0.0 <= item["rar_ci"][0] <= item["rar_damr"] <= item["rar_ci"][1] <= 100.0
        assert item["mcnemar_b"] + item["mcnemar_c"] == item["n_paired"] or (
            item["mcnemar_b"] + item["mcnemar_c"] <= item["n_paired"]
        )
        assert 0.0 <= item["p_value"] <= 1.0
    assert stats["irr"]["mean_cohen_kappa"] == 0.6261
    assert stats["irr"]["krippendorff_alpha"] == 0.9204
    assert stats["irr"]["krippendorff_units_used"] + stats["irr"][
        "krippendorff_units_skipped"
    ] == 42 * 2 * 8

    complete = stats["sensitivity"]["complete_case_records"]
    assert complete["n_records"] == 40
    assert len(complete["excluded_instance_ids"]) == 2
    deduped = stats["sensitivity"]["exclude_repeated_qid_keep_first"]
    assert deduped["n_records"] == 41
    assert len(deduped["dropped_instance_ids"]) == 1
    dropped = responses["records"][34]["instance_id"]
    assert deduped["dropped_instance_ids"] == [dropped]


def test_latency_v2_primary_uses_all_records_and_artifacts_disclose() -> None:
    latency = json.loads(
        (CHECKED_IN_V2 / "results" / "latency_summary_v2.json").read_text(
            encoding="utf-8"
        )
    )
    assert latency["primary"]["n_records"] == 42
    for stage in ("plan", "retrieve", "reason", "reflect", "total"):
        item = latency["primary"]["stages"][stage]
        assert item["n_values"] == 42
        assert item["min"] <= item["median"] <= item["max"]
        assert item["min"] <= item["p90"] <= item["p95"] <= item["max"]
    sensitivity = latency["sensitivity_legacy_threshold"]
    assert sensitivity["threshold_ms"] == 3000.0
    assert sensitivity["n_records"] == 5
    assert len(sensitivity["source_record_indices"]) == 5
    assert latency["cost"]["status"] == "not_available_in_v1_records"
    assert any(value > 0 for value in latency["outlier_counts_above_3000ms"].values())

    artifact14 = (
        CHECKED_IN_V2 / "artifacts" / "14-benchmark-results-v2.md"
    ).read_text(encoding="utf-8")
    assert "n=42" in artifact14
    assert "41 unique MathDial problem IDs" in artifact14
    assert "Missing judge cells" in artifact14
    artifact17 = (CHECKED_IN_V2 / "artifacts" / "17-latency-v2.md").read_text(
        encoding="utf-8"
    )
    assert "Primary analysis (no post-hoc exclusion)" in artifact17
    assert "n=42" in artifact17
    assert "n=5 records" in artifact17
    assert "not_available_in_v1_records" in artifact17


def test_equity_v2_output_is_synthetic_and_versioned() -> None:
    equity = json.loads(
        (CHECKED_IN_V2 / "results" / "equity_stress_summary_v2.json").read_text(
            encoding="utf-8"
        )
    )
    assert equity["schema_version"] == "2.0.0"
    assert equity["metric"] == "equity_token_metric@2.0.0"
    assert equity["n_groups"] == 50
    assert "synthetic" in equity["simulation_note"].lower()
    assert "stipulated" in equity["simulation_note"].lower()
    assert equity["v1_reference"]["n_groups"] == 50
    assert equity["metric"] == "equity_token_metric@2.0.0"


def test_normalize_side_handles_ties_single_judge_and_partial_labels() -> None:
    qwen_labels = {dimension: "yes" for dimension in DIMENSIONS}
    gpt20_labels = {dimension: None for dimension in DIMENSIONS}
    gpt120_labels = {dimension: "yes" for dimension in DIMENSIONS}
    gpt120_labels[DIMENSIONS[0]] = "no"  # tie with qwen
    gpt120_labels[DIMENSIONS[1]] = None  # single qwen judge
    side = {
        "response": "Tutor response",
        "labels_by_judge": {
            "qwen/qwen3.8-27b": qwen_labels,
            "openai/gpt-oss-20b": gpt20_labels,
            "openai/gpt-oss-120b": gpt120_labels,
        },
        "latency_ms": {"total": 12.5},
    }
    normalized = _normalize_side(side)
    assert normalized["response"] == "Tutor response"
    assert normalized["missing_judge_ids"] == ["openai/gpt-oss-20b"]
    assert normalized["incomplete_judge_ids"] == ["openai/gpt-oss-120b"]
    assert normalized["missing_label_cells"] == 8 + 1
    assert normalized["consensus_labels"][DIMENSIONS[0]] is None
    assert normalized["consensus_status"][DIMENSIONS[0]] == "tie"
    assert normalized["consensus_labels"][DIMENSIONS[1]] == "yes"
    assert normalized["consensus_status"][DIMENSIONS[1]] == "single_judge"
    assert normalized["consensus_vote_counts"][DIMENSIONS[1]] == 1
    assert normalized["consensus_labels"][DIMENSIONS[2]] == "yes"
    assert normalized["consensus_status"][DIMENSIONS[2]] == "majority"
    assert normalized["consensus_vote_counts"][DIMENSIONS[2]] == 2
