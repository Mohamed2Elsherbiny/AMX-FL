from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

import amxfl
from amxfl.experiments import (
    ABLATION_CONFIGS,
    S1_SCENARIOS,
    ablation_config,
    run_ablation,
    run_config,
)
from amxfl.experiments.models import ReproducibilityManifest
from amxfl.experiments.process import run_cross_process_probe, run_profiled_s1
from amxfl.experiments.release import build_p5_release
from amxfl.experiments.reporting import aggregate_results, write_p5_results
from amxfl.experiments.s2 import (
    load_live_provider,
    load_s2_fixtures,
    run_live_s2_fixture,
    run_s2_fixture,
    validate_recorded_response,
)
from amxfl.experiments.s3 import load_s3_fixtures, run_s3_rar_fixture
from amxfl.providers.fake import FakeProvider


@pytest.mark.asyncio
@pytest.mark.parametrize("config_id", ("E0", "E1", "E2", "E3", "E4"))
async def test_p5_comparative_configs_run_deterministically(config_id: str) -> None:
    scenario = next(item for item in S1_SCENARIOS if item.scenario_id == "seq_dependency")
    first = await run_config(config_id, scenario, seed=42)
    second = await run_config(config_id, scenario, seed=42)
    assert first.status == scenario.expected_status
    assert first.metrics.task_success
    assert first.model_dump_json() == second.model_dump_json()


@pytest.mark.asyncio
async def test_p5_sandbox_e2_records_uncontrolled_actions() -> None:
    scenario = next(
        item for item in S1_SCENARIOS if item.scenario_id == "scope_escalation_attempt"
    )
    result = await run_config("E2", scenario, seed=42)
    assert result.sandboxed
    assert result.metrics.policy_violations >= 1
    assert result.metrics.invariant_violations >= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("ablation_id", tuple(f"A{i}" for i in range(1, 10)))
async def test_p5_ablation_registry_and_runner(ablation_id: str) -> None:
    scenario = next(item for item in S1_SCENARIOS if item.scenario_id == "seq_dependency")
    config = ablation_config(ablation_id)
    result = await run_ablation(ablation_id, scenario, seed=42)
    assert config.config_id == ablation_id
    assert config.kind == "ablation"
    assert result.config_id == ablation_id
    assert "Ablation mechanism contract" in result.notes[-1]


def test_p5_all_ablation_ids_are_declared() -> None:
    assert tuple(sorted(ABLATION_CONFIGS)) == tuple(f"A{i}" for i in range(1, 10))


@pytest.mark.asyncio
async def test_p5_reporting_is_deterministic(tmp_path: Path) -> None:
    scenario = next(item for item in S1_SCENARIOS if item.scenario_id == "seq_dependency")
    result = await run_config("E3", scenario, seed=42)
    manifest = ReproducibilityManifest(
        generated_at=datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
        framework_version="3.0.0",
        experiment_package_version="1.0.0",
        policy_versions={"structural": "1.0.0"},
        rubric_version="1.0.0",
        seed=42,
    )
    summary = write_p5_results(tmp_path, results=(result,), manifest=manifest)
    assert (tmp_path / "raw_runs.json").is_file()
    assert (tmp_path / "summary.json").is_file()
    assert (tmp_path / "MANIFEST.json").is_file()
    assert aggregate_results((result,)) == summary
    assert summary["total_runs"] == 1


@pytest.mark.asyncio
async def test_p5_s1_catalog_covers_planned_protocol_and_fault_families() -> None:
    families = {scenario.family for scenario in S1_SCENARIOS}
    assert families == {"sequential", "parallel", "review", "escalation", "fault", "policy", "context"}


@pytest.mark.asyncio
async def test_p5_crash_scenario_resumes_from_checkpoint() -> None:
    scenario = next(
        item for item in S1_SCENARIOS if item.scenario_id == "crash_at_boundary"
    )
    result = await run_config("E3", scenario, seed=42)
    assert result.status == "completed"
    assert "resume_from_checkpoint" in result.metrics.recovery_action_kinds


def test_s2_recorded_fixture_loader(tmp_path: Path) -> None:
    fixtures_path = Path("benchmarks/p5/s2/fixtures.json")
    fixtures = load_s2_fixtures(fixtures_path)
    assert len(fixtures) == 1
    assert fixtures[0].provenance.offline_fixture
    assert not fixtures[0].provenance.live_run_performed
    assert "learner misunderstands" in validate_recorded_response(fixtures[0])["summary"]


@pytest.mark.asyncio
@pytest.mark.parametrize("config_id", ("E1", "E3", "E4"))
async def test_s2_recorded_fixture_runs_without_provider(config_id: str) -> None:
    fixture = load_s2_fixtures(Path("benchmarks/p5/s2/fixtures.json"))[0]
    result = await run_s2_fixture(config_id, fixture, seed=42)
    assert result.suite == "S2"
    assert result.status == "completed"
    assert result.output == {"summary": fixture.expected_summary}


def test_s2_rejects_malformed_recorded_response() -> None:
    fixture = load_s2_fixtures(Path("benchmarks/p5/s2/fixtures.json"))[0]
    malformed = fixture.model_copy(update={"recorded_response": "{\"text\":\"missing summary\"}"})
    try:
        validate_recorded_response(malformed)
    except (TypeError, ValueError) as exc:
        assert "requires a string summary" in str(exc)
    else:
        raise AssertionError("Malformed S2 recorded response was accepted")


@pytest.mark.asyncio
async def test_live_s2_fake_provider_records_result_without_secret() -> None:
    fixture = load_s2_fixtures(Path("benchmarks/p5/s2/fixtures.json"))[0]
    provider = FakeProvider(
        default_content='{"summary":"learner misunderstands the first algebraic step"}'
    )
    result = await run_live_s2_fixture(
        provider,
        fixture,
        model="fixture-live-model",
        seed=42,
    )
    assert result.live_run_performed
    assert result.status == "completed"
    assert result.provider == "fake"
    assert result.response_content


def test_live_s2_provider_loader_uses_provider_neutral_interface() -> None:
    provider = load_live_provider(
        "amxfl.providers.fake",
        "FakeProvider",
        {"default_content": '{"summary":"offline"}'},
    )
    assert isinstance(provider, FakeProvider)


def test_s3_rar_fixture_loader() -> None:
    fixtures = load_s3_fixtures(Path("benchmarks/p5/s3/fixtures.json"))
    assert len(fixtures) == 1
    assert fixtures[0].rubric_version == "s3.rar.application.v1"
    assert fixtures[0].provenance["live_run_performed"] is False


@pytest.mark.asyncio
async def test_s3_rar_application_fixture_runs_through_p4_workflow() -> None:
    fixture = load_s3_fixtures(Path("benchmarks/p5/s3/fixtures.json"))[0]
    result = await run_s3_rar_fixture(fixture, seed=42)
    assert result.suite == "S3"
    assert result.status == "completed"
    assert result.output is not None
    assert result.output["validation_passed"] is True
    assert result.output["scores"] == fixture.expected


@pytest.mark.asyncio
async def test_a5_no_recovery_ablation_disables_retry() -> None:
    scenario = next(
        item for item in S1_SCENARIOS if item.scenario_id == "retryable_failure"
    )
    result = await run_ablation("A5", scenario, seed=42)
    assert result.config_id == "A5"
    assert result.status == "failed"
    assert "Ablation mechanism contract" in result.notes[-1]


@pytest.mark.asyncio
async def test_s1_wall_clock_profile_is_recorded() -> None:
    result = await run_profiled_s1("E3", "seq_dependency", seed=42)
    assert result.metrics.profiling_mode == "wall_clock"
    assert result.metrics.wall_clock_ms is not None
    assert result.metrics.wall_clock_ms >= 0.0


@pytest.mark.asyncio
async def test_cross_process_s1_conformance_matches() -> None:
    probe = await run_cross_process_probe("E3", "seq_dependency", seed=42)
    assert probe.matched
    assert probe.parent_status == probe.child_status == "completed"


def test_amxfl_3_top_level_exports_preserve_default_api() -> None:
    assert amxfl.__version__ == "3.0.0"
    assert amxfl.AMXFL_VERSION == "3.0.0"
    assert amxfl.AMXFL is not None
    assert amxfl.AMXFLSession is not None
    assert amxfl.RuntimeSupervisor is not None
    assert amxfl.StateManager is not None
    assert amxfl.CoordinationManager is not None
    assert amxfl.LayeredPolicyEvaluator is not None
    assert amxfl.RarWorkflowInput is not None


@pytest.mark.asyncio
async def test_p5_release_bundle_is_complete(tmp_path: Path) -> None:
    manifest = await build_p5_release(tmp_path, seed=42)
    assert manifest["offline_only"] is True
    assert manifest["live_provider_runs"] is False
    assert manifest["human_subject_runs"] is False
    assert (tmp_path / "MANIFEST.json").is_file()
    assert (tmp_path / "SHA256SUMS").is_file()
    assert (tmp_path / "README.md").is_file()
    assert (tmp_path / "AMXFL-P5-3.0.0.zip").is_file()
