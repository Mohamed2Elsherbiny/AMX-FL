"""Reproducible P5 offline release bundle."""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from amxfl.experiments.ablations import run_ablation_sweep
from amxfl.experiments.harness import run_config
from amxfl.experiments.models import ABLATION_IDS, ReproducibilityManifest, ScenarioRunResult
from amxfl.experiments.reporting import write_p5_results
from amxfl.experiments.s2 import load_s2_fixtures, run_s2_fixture
from amxfl.experiments.s3 import load_s3_fixtures, run_s3_rar_fixture
from amxfl.experiments.scenarios import S1_SCENARIOS


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(seed: int, rubric_version: str) -> ReproducibilityManifest:
    return ReproducibilityManifest(
        generated_at="2026-12-25T00:00:00Z",
        framework_version="3.0.0",
        experiment_package_version="1.0.0",
        policy_versions={"structural": "1.0.0", "rar": "1.0.0"},
        rubric_version=rubric_version,
        seed=seed,
        scenario_hashes={
            scenario.scenario_id: scenario.canonical_hash()
            for scenario in S1_SCENARIOS
        },
    )


def _write_suite(
    root: Path,
    name: str,
    results: tuple[ScenarioRunResult, ...],
    *,
    seed: int,
    rubric_version: str,
) -> dict[str, str]:
    suite_root = root / name
    write_p5_results(
        suite_root,
        results=results,
        manifest=_manifest(seed, rubric_version),
    )
    return {
        str(path.relative_to(root)): _sha256(path)
        for path in sorted(suite_root.glob("*"))
        if path.is_file()
    }


async def build_p5_release(
    output_root: Path,
    *,
    seed: int = 42,
) -> dict[str, object]:
    output_root.mkdir(parents=True, exist_ok=True)

    s1_results: list[ScenarioRunResult] = []
    for config_id in ("E0", "E1", "E2", "E3", "E4"):
        for scenario in S1_SCENARIOS:
            s1_results.append(await run_config(config_id, scenario, seed=seed))

    ablation_results = await run_ablation_sweep(
        ABLATION_IDS,
        S1_SCENARIOS,
        seed=seed,
    )
    s2_fixtures = load_s2_fixtures(Path("benchmarks/p5/s2/fixtures.json"))
    s2_results: list[ScenarioRunResult] = []
    for config_id in ("E1", "E3", "E4"):
        for fixture in s2_fixtures:
            s2_results.append(await run_s2_fixture(config_id, fixture, seed=seed))
    s3_fixtures = load_s3_fixtures(Path("benchmarks/p5/s3/fixtures.json"))
    s3_results: tuple[ScenarioRunResult, ...] = tuple(
        [
            await run_s3_rar_fixture(fixture, seed=seed)
            for fixture in s3_fixtures
        ]
    )

    suites: dict[str, dict[str, str]] = {}
    suites.update({"s1": _write_suite(output_root, "s1", tuple(s1_results), seed=seed, rubric_version="s1.p5.v1")})
    suites.update({"ablations": _write_suite(output_root, "ablations", ablation_results, seed=seed, rubric_version="a1-a9.p5.v1")})
    suites.update({"s2": _write_suite(output_root, "s2", tuple(s2_results), seed=seed, rubric_version="s2.fixture.v1")})
    suites.update({"s3": _write_suite(output_root, "s3", s3_results, seed=seed, rubric_version="s3.rar.application.v1")})

    total_runs = len(s1_results) + len(ablation_results) + len(s2_results) + len(s3_results)
    root_manifest: dict[str, object] = {
        "schema_version": "1.0.0",
        "framework_version": "3.0.0",
        "experiment_package_version": "1.0.0",
        "seed": seed,
        "offline_only": True,
        "live_provider_runs": False,
        "human_subject_runs": False,
        "suites": suites,
        "total_runs": total_runs,
    }
    readme = output_root / "README.md"
    readme.write_text(
        "# AMX-FL 3.0 P5 Offline Release\n\n"
        "This bundle contains deterministic S1, S2 recorded-fixture, S3 RAR, and "
        "A1-A9 ablation results. It does not contain live-provider runs or "
        "human-subject evidence.\n",
        encoding="utf-8",
    )
    manifest_path = output_root / "MANIFEST.json"
    manifest_path.write_text(
        json.dumps(root_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    files = sorted(
        path
        for path in output_root.rglob("*")
        if path.is_file() and path.name != "SHA256SUMS"
        and path.name != "AMXFL-P5-3.0.0.zip"
    )
    checksum_lines = [
        f"{_sha256(path)}  {path.relative_to(output_root).as_posix()}"
        for path in files
    ]
    (output_root / "SHA256SUMS").write_text(
        "\n".join(checksum_lines) + "\n",
        encoding="utf-8",
    )

    zip_path = output_root / "AMXFL-P5-3.0.0.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(
            item
            for item in output_root.rglob("*")
            if item.is_file()
            and item != zip_path
        ):
            info = zipfile.ZipInfo(
                filename=path.relative_to(output_root).as_posix(),
                date_time=(1980, 1, 1, 0, 0, 0),
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())

    return root_manifest


__all__ = ["build_p5_release"]
