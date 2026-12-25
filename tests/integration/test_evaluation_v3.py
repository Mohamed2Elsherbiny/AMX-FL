from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

import pytest

from amxfl.evaluation import DIMENSIONS, JUDGES, run_evaluation_v3
from amxfl.evaluation.rejudge_v3 import RejudgeValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
V1_ROOT = REPO_ROOT / "benchmarks" / "v1"
V2_ROOT = REPO_ROOT / "benchmarks" / "v2"
V3_ROOT = REPO_ROOT / "benchmarks" / "v3"
CAPTURE_PATH = V3_ROOT / "rejudge" / "raw_judge_responses_v3.json"


def _tree_bytes(root: Path) -> dict[Path, bytes]:
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def test_v3_generation_is_deterministic_and_matches_checked_in(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    run_evaluation_v3(V1_ROOT, first, CAPTURE_PATH)
    run_evaluation_v3(V1_ROOT, second, CAPTURE_PATH)

    first_files = _tree_bytes(first)
    second_files = _tree_bytes(second)
    assert first_files == second_files
    assert first_files

    checked_in = _tree_bytes(V3_ROOT)
    assert first_files.keys() == checked_in.keys()
    for relative, payload in first_files.items():
        assert payload == checked_in[relative], f"stale v3 output: {relative}"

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


def test_v3_fills_only_missing_cells_and_recomputes_statistics() -> None:
    stats = json.loads(
        (V3_ROOT / "results" / "stats_summary_v3.json").read_text(encoding="utf-8")
    )
    assert stats["schema_version"] == "3.0.0"
    assert stats["analysis_version"] == "3.0.0"
    assert stats["n_records"] == 42
    assert stats["n_unique_instances"] == 42
    assert stats["n_unique_qids"] == 41
    assert stats["duplicate_qids"] == {"6000063": 2}

    missing = stats["judge_label_summary"]
    assert missing["total_judge_cells"] == 42 * 2 * 8 * 3
    assert missing["missing_judge_cells"] == 0
    assert missing["missing_fraction"] == 0.0
    assert missing["affected_records"] == []
    assert missing["consensus_status_counts"] == {"majority": 669, "tie": 3}

    assert stats["overall"]["baseline_mean_damr"] == 79.89
    assert stats["overall"]["rar_mean_damr"] == 96.65
    assert stats["irr"]["mean_cohen_kappa"] == 0.623
    assert stats["irr"]["krippendorff_alpha"] == 0.9044
    assert stats["irr"]["krippendorff_units_used"] == 42 * 2 * 8
    assert stats["irr"]["krippendorff_units_skipped"] == 0

    complete = stats["sensitivity"]["complete_case_records"]
    assert complete["n_records"] == 42
    assert complete["excluded_instance_ids"] == []
    assert complete["overall"] == stats["overall"]
    deduped = stats["sensitivity"]["exclude_repeated_qid_keep_first"]
    assert deduped["n_records"] == 41
    assert len(deduped["dropped_instance_ids"]) == 1

    expected_dimensions = {
        "mistake_identification": (41, 78.05, 85.37, 0.0, 0.25),
        "mistake_location": (41, 78.05, 87.80, 0.0, 0.125),
        "revealing_of_the_answer": (42, 9.52, 100.00, 0.0, None),
        "providing_guidance": (41, 87.80, 100.00, 0.0, 0.0625),
        "actionability": (42, 88.10, 100.00, 0.0, 0.0625),
        "coherence": (42, 97.62, 100.00, 0.0, 1.0),
        "tutor_tone": (42, 100.00, 100.00, 0.0, 1.0),
        "human_likeness": (42, 100.00, 100.00, 0.0, 1.0),
    }
    for dimension, (n_paired, base, rar, b, p_value) in expected_dimensions.items():
        item = stats["dimensions"][dimension]
        assert item["n_paired"] == n_paired
        assert item["base_damr"] == base
        assert item["rar_damr"] == rar
        assert item["mcnemar_b"] == int(b)
        if p_value is not None:
            assert item["p_value"] == pytest.approx(p_value, abs=1e-12)
        else:
            assert item["p_value"] < 0.001

    provenance = stats["rejudge_provenance"]
    assert provenance["n_calls"] == 3
    assert provenance["n_label_cells_filled"] == 24
    assert provenance["source_record_indices"] == [24, 41]
    assert provenance["judge_models"] == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
    ]
    assert provenance["parameters"] == {
        "max_tokens": 4096,
        "seed": 0,
        "temperature": 0.0,
    }
    assert provenance["prior_v2_missing_cells"] == 24
    assert provenance["remaining_missing_cells"] == 0
    assert any("not strictly deterministic" in note for note in provenance["limitations"])
    capture_sha = hashlib.sha256(CAPTURE_PATH.read_bytes()).hexdigest()
    assert provenance["supplement_sha256"] == capture_sha
    assert stats["source_files"][
        "benchmarks/v3/rejudge/raw_judge_responses_v3.json"
    ] == capture_sha

    v3_responses = json.loads(
        (V3_ROOT / "responses" / "benchmark_responses_v3.json").read_text(
            encoding="utf-8"
        )
    )
    v2_responses = json.loads(
        (V2_ROOT / "responses" / "benchmark_responses_v2.json").read_text(
            encoding="utf-8"
        )
    )
    assert v3_responses["record_count"] == 42
    assert [record["instance_id"] for record in v3_responses["records"]] == [
        record["instance_id"] for record in v2_responses["records"]
    ]
    assert v3_responses["rejudge_applied"]["n_calls"] == 3
    assert v3_responses["rejudge_applied"]["n_label_cells_filled"] == 24

    capture = json.loads(CAPTURE_PATH.read_text(encoding="utf-8"))
    expected_capture = {
        (call["source_record_index"], call["side"], call["judge_model"]): call[
            "parsed_labels"
        ]
        for call in capture["calls"]
    }
    added_cells = 0
    for v2_record, v3_record in zip(
        v2_responses["records"], v3_responses["records"]
    ):
        for side_name in ("baseline", "rar"):
            v2_side = v2_record[side_name]
            v3_side = v3_record[side_name]
            assert v3_side["missing_label_cells"] == 0
            for judge in JUDGES:
                for dimension in DIMENSIONS:
                    old = v2_side["labels_by_judge"][judge][dimension]
                    new = v3_side["labels_by_judge"][judge][dimension]
                    if old is not None:
                        assert new == old, (
                            f"existing label changed at {v3_record['source_record_index']} "
                            f"{side_name} {judge} {dimension}"
                        )
                    else:
                        assert new is not None
                        added_cells += 1
                        key = (
                            v3_record["source_record_index"],
                            side_name,
                            judge,
                        )
                        assert new == expected_capture[key][dimension]
    assert added_cells == 24

    baseline_24 = v3_responses["records"][24]["baseline"]
    assert baseline_24["missing_judge_ids"] == []
    assert baseline_24["rejudge_applied"] is True
    assert baseline_24["rejudge_judge_ids"] == ["openai/gpt-oss-20b"]
    baseline_41 = v3_responses["records"][41]["baseline"]
    assert baseline_41["missing_judge_ids"] == []
    assert baseline_41["rejudge_judge_ids"] == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
    ]


def test_v3_artifacts_provenance_and_readme_disclose_rejudge() -> None:
    artifact14 = (V3_ROOT / "artifacts" / "14-benchmark-results-v3.md").read_text(
        encoding="utf-8"
    )
    assert "Artifact 14 v3" in artifact14
    assert "79.89" in artifact14
    assert "96.65" in artifact14
    assert "Missing judge cells after re-judge: **0**" in artifact14
    assert "3 judge-group calls filling 24 cells" in artifact14

    artifact15 = (V3_ROOT / "artifacts" / "15-statistics-v3.md").read_text(
        encoding="utf-8"
    )
    assert "Artifact 15 v3" in artifact15
    assert "v3 re-judge supplement" in artifact15
    assert "No missing judge cells remain" in artifact15
    assert "max_tokens=4096" in artifact15
    assert "not strictly deterministic" in artifact15

    artifact16 = (V3_ROOT / "artifacts" / "16-multiparty-equity-v3.md").read_text(
        encoding="utf-8"
    )
    assert "Artifact 16 v3" in artifact16
    assert "synthetic mechanism stress-test only" in artifact16
    assert "does not affect this label-independent analysis" in artifact16

    artifact17 = (V3_ROOT / "artifacts" / "17-latency-v3.md").read_text(
        encoding="utf-8"
    )
    assert "Artifact 17 v3" in artifact17
    assert "not_available_in_v1_records" in artifact17
    assert "does not affect this label-independent analysis" in artifact17

    provenance = (V3_ROOT / "rejudge" / "PROVENANCE.md").read_text(
        encoding="utf-8"
    )
    assert "v3 Re-judge Supplement Provenance" in provenance
    assert "max_tokens=1200" in provenance
    assert "max_tokens=4096" in provenance
    assert "seed=0" in provenance
    assert "not strictly deterministic" in provenance
    assert not re.search(r"gsk_[A-Za-z0-9]{16,}", provenance)

    readme = (V3_ROOT / "README.md").read_text(encoding="utf-8")
    assert "Versioned evaluation/statistics v3" in readme
    assert "--version 3" in readme
    assert "no secrets" in readme.lower()
    assert "not strictly deterministic" in readme.lower()

    for path in V3_ROOT.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"gsk_[A-Za-z0-9]{16,}", text), path
        assert "/tmp/opencode" not in text, path


def test_v3_generation_rejects_tampered_capture(tmp_path: Path) -> None:
    capture = json.loads(CAPTURE_PATH.read_text(encoding="utf-8"))
    tampered = copy.deepcopy(capture)
    tampered["calls"][0]["parsed_labels"]["coherence"] = "no"
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    output = tmp_path / "out"
    with pytest.raises(RejudgeValidationError):
        run_evaluation_v3(V1_ROOT, output, tampered_path)
    assert not output.exists()
