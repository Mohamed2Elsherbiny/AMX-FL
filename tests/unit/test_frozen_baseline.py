from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _verify_manifest(root: Path) -> None:
    lines = (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert lines
    for line in lines:
        expected, rel_path = line.split("  ", 1)
        target = root / rel_path
        assert target.is_file(), f"missing frozen file: {target}"
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual == expected, f"checksum mismatch for {target}"
    frozen_files = [
        path
        for path in root.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix != ".pyc"
    ]
    assert len(lines) == len(frozen_files) - 2


@pytest.mark.parametrize("directory", ["benchmarks/v1", "legacy"])
def test_frozen_v1_manifests_remain_intact(directory: str) -> None:
    _verify_manifest(REPO_ROOT / directory)


def test_v1_datasets_and_results_are_present() -> None:
    expected = [
        REPO_ROOT / "benchmarks/v1/datasets/mathdial_test.csv",
        REPO_ROOT / "benchmarks/v1/datasets/mrbench_sample.json",
        REPO_ROOT / "benchmarks/v1/responses/benchmark_responses.json",
        REPO_ROOT / "benchmarks/v1/results/stats_summary.json",
        REPO_ROOT / "benchmarks/v1/results/multiparty_results.json",
        REPO_ROOT / "benchmarks/v1/results/latency_results.json",
        REPO_ROOT / "benchmarks/v1/artifacts/14-benchmark-results.md",
    ]
    assert all(path.is_file() for path in expected)
