"""Wall-clock profiling and cross-process S1 conformance probes."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from time import perf_counter
from typing import Any

from pydantic import Field

from amxfl.core.contracts import StrictModel
from amxfl.experiments.harness import run_config
from amxfl.experiments.models import ScenarioRunResult
from amxfl.experiments.scenarios import scenario_by_id


class CrossProcessConformance(StrictModel):
    config_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    parent_status: str
    child_status: str
    parent_fingerprint: str
    child_fingerprint: str
    matched: bool
    child_wall_clock_ms: float = Field(ge=0.0)
    limitation: str = "No distributed workflow backend; process boundary validates result conformance only."


def _normalized(result: ScenarioRunResult) -> dict[str, Any]:
    payload = result.model_dump(mode="json")
    payload.pop("run_id", None)
    payload.pop("notes", None)
    payload["metrics"].pop("wall_clock_ms", None)
    payload["metrics"].pop("profiling_mode", None)
    return payload


async def run_profiled_s1(
    config_id: str,
    scenario_id: str,
    *,
    seed: int = 42,
) -> ScenarioRunResult:
    started = perf_counter()
    result = await run_config(config_id, scenario_by_id(scenario_id), seed=seed)
    elapsed_ms = (perf_counter() - started) * 1000.0
    metrics = result.metrics.model_copy(
        update={
            "wall_clock_ms": round(elapsed_ms, 3),
            "profiling_mode": "wall_clock",
        }
    )
    return result.model_copy(update={"metrics": metrics})


async def run_cross_process_probe(
    config_id: str,
    scenario_id: str,
    *,
    seed: int = 42,
) -> CrossProcessConformance:
    parent = await run_profiled_s1(config_id, scenario_id, seed=seed)
    started = perf_counter()
    completed = await asyncio.to_thread(
        subprocess.run,
        [
            sys.executable,
            "-m",
            "amxfl.experiments",
            "--worker",
            "--worker-config",
            config_id,
            "--worker-scenario",
            scenario_id,
            "--seed",
            str(seed),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    elapsed_ms = (perf_counter() - started) * 1000.0
    child_payload = json.loads(completed.stdout.strip().splitlines()[-1])
    child = ScenarioRunResult.model_validate(child_payload)
    from amxfl.observability.tracing import canonical_hash

    parent_payload = _normalized(parent)
    child_payload_normalized = _normalized(child)
    return CrossProcessConformance(
        config_id=config_id,
        scenario_id=scenario_id,
        parent_status=parent.status,
        child_status=child.status,
        parent_fingerprint=canonical_hash(parent_payload),
        child_fingerprint=canonical_hash(child_payload_normalized),
        matched=canonical_hash(parent_payload) == canonical_hash(child_payload_normalized),
        child_wall_clock_ms=round(elapsed_ms, 3),
    )


__all__ = [
    "CrossProcessConformance",
    "run_cross_process_probe",
    "run_profiled_s1",
]
