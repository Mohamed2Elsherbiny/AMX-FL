"""Offline P5 CLI: python -m amxfl.experiments."""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from amxfl.experiments.ablations import run_ablation_sweep
from amxfl.experiments.harness import run_config
from amxfl.experiments.models import (
    CONFIG_E0,
    CONFIG_E1,
    CONFIG_E2,
    CONFIG_E3,
    CONFIG_E4,
    ReproducibilityManifest,
    ScenarioRunResult,
)
from amxfl.experiments.process import run_cross_process_probe, run_profiled_s1
from amxfl.experiments.release import build_p5_release
from amxfl.experiments.reporting import write_p5_results
from amxfl.experiments.s2 import (
    LiveS2Result,
    load_live_provider,
    load_s2_fixtures,
    run_live_s2_fixture,
    run_s2_fixture,
    write_live_s2_results,
)
from amxfl.experiments.s3 import load_s3_fixtures, run_s3_rar_fixture
from amxfl.experiments.scenarios import S1_SCENARIOS
from amxfl.observability.tracing import canonical_hash


async def _run(args: argparse.Namespace) -> int:
    if args.live_s2:
        if not args.provider_module or not args.provider_class or not args.live_model:
            raise ValueError(
                "Live S2 requires --provider-module, --provider-class, and --live-model"
            )
        provider_config = (
            json.loads(args.provider_config)
            if args.provider_config
            else {}
        )
        provider = load_live_provider(
            args.provider_module,
            args.provider_class,
            provider_config,
        )
        fixtures = load_s2_fixtures(args.s2_fixtures)
        live_results: tuple[LiveS2Result, ...] = tuple(
            [
                await run_live_s2_fixture(
                    provider,
                    fixture,
                    model=args.live_model,
                    temperature=args.temperature,
                    timeout_s=args.timeout,
                    seed=args.seed,
                )
                for fixture in fixtures
            ]
        )
        live_summary = write_live_s2_results(args.output, results=live_results)
        print(
            f"[live-s2] wrote {live_summary['runs']} runs to {args.output}; "
            f"completed={live_summary['completed']}"
        )
        return 0
    if args.release:
        release_manifest = await build_p5_release(args.output, seed=args.seed)
        print(
            f"[p5 release] wrote {release_manifest['total_runs']} runs to {args.output}"
        )
        return 0
    if args.worker:
        result = await run_profiled_s1(
            args.worker_config,
            args.worker_scenario,
            seed=args.seed,
        )
        print(result.model_dump_json())
        return 0
    if args.cross_process:
        conformance = await run_cross_process_probe(
            args.worker_config,
            args.worker_scenario,
            seed=args.seed,
        )
        print(conformance.model_dump_json())
        if not conformance.matched:
            return 1
        return 0
    if args.suite == "S3":
        s3_fixtures = load_s3_fixtures(args.s3_fixtures)
        s3_results: list[ScenarioRunResult] = []
        for s3_fixture in s3_fixtures:
            s3_results.append(await run_s3_rar_fixture(s3_fixture, seed=args.seed))
        result_tuple = tuple(s3_results)
        manifest = ReproducibilityManifest(
            generated_at=datetime.now(UTC).isoformat(),
            framework_version="3.0.0",
            experiment_package_version="1.0.0",
            policy_versions={"structural": "1.0.0", "rar": "1.0.0"},
            rubric_version="s3.rar.application.v1",
            seed=args.seed,
            config_hashes={"E3": "p4-rar-offline-fixture"},
            scenario_hashes={
                s3_fixture.fixture_id: canonical_hash(
                    s3_fixture.model_dump(mode="json")
                )
                for s3_fixture in s3_fixtures
            },
        )
    elif args.suite == "S2":
        s2_fixtures = load_s2_fixtures(args.s2_fixtures)
        configs = tuple(args.config or (CONFIG_E1, CONFIG_E3, CONFIG_E4))
        s2_results: list[ScenarioRunResult] = []
        for config_id in configs:
            for s2_fixture in s2_fixtures:
                s2_results.append(
                    await run_s2_fixture(config_id, s2_fixture, seed=args.seed)
                )
        result_tuple = tuple(s2_results)
        manifest = ReproducibilityManifest(
            generated_at=datetime.now(UTC).isoformat(),
            framework_version="3.0.0",
            experiment_package_version="1.0.0",
            policy_versions={"structural": "1.0.0"},
            rubric_version="s2.fixture.v1",
            seed=args.seed,
            config_hashes={config_id: "offline-synthetic" for config_id in configs},
            scenario_hashes={
                s2_fixture.task_id: canonical_hash(
                    s2_fixture.model_dump(mode="json")
                )
                for s2_fixture in s2_fixtures
            },
        )
    elif args.config:
        configs = tuple(args.config)
        s1_results: list[ScenarioRunResult] = []
        for config_id in configs:
            for scenario in S1_SCENARIOS:
                if args.profile:
                    s1_results.append(
                        await run_profiled_s1(
                            config_id,
                            scenario.scenario_id,
                            seed=args.seed,
                        )
                    )
                else:
                    s1_results.append(
                        await run_config(config_id, scenario, seed=args.seed)
                    )
        result_tuple = tuple(s1_results)
        manifest = ReproducibilityManifest(
            generated_at=datetime.now(UTC).isoformat(),
            framework_version="3.0.0",
            experiment_package_version="1.0.0",
            policy_versions={"structural": "1.0.0"},
            rubric_version="1.0.0",
            seed=args.seed,
            config_hashes={config_id: "offline-synthetic" for config_id in configs},
            scenario_hashes={s.scenario_id: s.canonical_hash() for s in S1_SCENARIOS},
        )
    else:
        ablations = tuple(args.ablation)
        result_tuple = await run_ablation_sweep(ablations, S1_SCENARIOS, seed=args.seed)
        manifest = ReproducibilityManifest(
            generated_at=datetime.now(UTC).isoformat(),
            framework_version="3.0.0",
            experiment_package_version="1.0.0",
            policy_versions={"structural": "1.0.0"},
            rubric_version="1.0.0",
            seed=args.seed,
            config_hashes={item: "offline-synthetic" for item in ablations},
            scenario_hashes={s.scenario_id: s.canonical_hash() for s in S1_SCENARIOS},
        )

    summary = write_p5_results(args.output, results=result_tuple, manifest=manifest)
    print(
        f"[p5] wrote {len(result_tuple)} runs to {args.output}; "
        f"total invariant violations={sum(v['invariant_violations'] for v in summary['configs'].values())}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run reproducible AMX-FL P5 S1 experiments")
    parser.add_argument("--config", action="append", choices=(CONFIG_E0, CONFIG_E1, CONFIG_E2, CONFIG_E3, CONFIG_E4))
    parser.add_argument("--ablation", action="append", choices=tuple(f"A{i}" for i in range(1, 10)))
    parser.add_argument("--suite", choices=("S1", "S2", "S3"), default="S1")
    parser.add_argument(
        "--s2-fixtures",
        type=Path,
        default=Path("benchmarks/p5/s2/fixtures.json"),
        help="Recorded S2 JSON fixtures; no live provider calls",
    )
    parser.add_argument(
        "--s3-fixtures",
        type=Path,
        default=Path("benchmarks/p5/s3/fixtures.json"),
        help="Offline S3 RAR application-quality fixtures",
    )
    parser.add_argument("--worker", action="store_true", help="Run as a cross-process S1 worker")
    parser.add_argument("--worker-config", choices=(CONFIG_E0, CONFIG_E1, CONFIG_E2, CONFIG_E3, CONFIG_E4), default=CONFIG_E3)
    parser.add_argument("--worker-scenario", default="seq_dependency")
    parser.add_argument("--cross-process", action="store_true", help="Run parent/child process conformance probe")
    parser.add_argument("--profile", action="store_true", help="Add wall-clock timing to S1 runs")
    parser.add_argument("--release", action="store_true", help="Build the complete offline P5 release bundle")
    parser.add_argument("--live-s2", action="store_true", help="Opt-in live S2 provider run")
    parser.add_argument("--provider-module", help="Python module providing a ModelProvider class")
    parser.add_argument("--provider-class", help="Provider class name")
    parser.add_argument("--provider-config", help="Provider constructor kwargs as JSON")
    parser.add_argument("--live-model", help="Model identifier for live S2 calls")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=Path("benchmarks/p5/results"))
    args = parser.parse_args(argv)
    if args.config and args.ablation:
        parser.error("use --config or --ablation, not both")
    if not args.config:
        args.ablation = args.ablation or ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9"]
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
