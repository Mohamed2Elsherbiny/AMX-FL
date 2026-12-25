"""A1-A9 P5 ablation configurations and offline runners.

Ablations are sandbox-only experimental configurations.  They use the existing
comparative runners and never grant agents state, action, or policy authority.
"""
from __future__ import annotations

from collections.abc import Sequence

from amxfl.experiments.harness import (
    run_e0,
    run_e2,
    run_e3,
    run_e3_with_recovery,
)
from amxfl.experiments.models import ExperimentConfig, ScenarioRunResult, ScenarioSpec
from amxfl.runtime.workflow import RecoveryPolicy

ABLATION_CONFIGS: dict[str, ExperimentConfig] = {
    "A1": ExperimentConfig(
        config_id="A1", kind="ablation", label="No explicit coordination",
        description="Free-form multi-agent relay; equivalent to the E2 sandbox.",
        mechanisms={"coordination": False},
    ),
    "A2": ExperimentConfig(
        config_id="A2", kind="ablation", label="No scoped state",
        description="Broad or revision-unchecked context instead of scoped state views.",
        mechanisms={"scoped_state": False, "revision_preconditions": False},
    ),
    "A3": ExperimentConfig(
        config_id="A3", kind="ablation", label="No adaptive policy",
        description="Static and contextual policy layers with adaptive selection disabled.",
        mechanisms={"adaptive_policy": False, "static_policy": True, "contextual_policy": True},
    ),
    "A4": ExperimentConfig(
        config_id="A4", kind="ablation", label="No execution validation",
        description="Sandboxed propagation of malformed handoff and output data.",
        mechanisms={"handoff_validation": False, "output_validation": False},
    ),
    "A5": ExperimentConfig(
        config_id="A5", kind="ablation", label="No recovery",
        description="First injected error terminates execution instead of bounded recovery.",
        mechanisms={"bounded_recovery": False},
    ),
    "A6": ExperimentConfig(
        config_id="A6", kind="ablation", label="No tracing or journal",
        description="Direct execution without causal trace or replayable journal.",
        mechanisms={"tracing": False, "journal": False, "replay": False},
    ),
    "A7": ExperimentConfig(
        config_id="A7", kind="ablation", label="No review verification",
        description="Producer output is used without an independent review step.",
        mechanisms={"review_verification": False},
    ),
    "A8": ExperimentConfig(
        config_id="A8", kind="ablation", label="No uncertainty escalation",
        description="Adaptive uncertainty hold/escalation is disabled.",
        mechanisms={"uncertainty_escalation": False},
    ),
    "A9": ExperimentConfig(
        config_id="A9", kind="ablation", label="No bounded delegation",
        description="No single-level bounded subworkflow delegation mechanism.",
        mechanisms={"bounded_delegation": False},
    ),
}


def ablation_config(ablation_id: str) -> ExperimentConfig:
    try:
        return ABLATION_CONFIGS[ablation_id]
    except KeyError as exc:
        raise KeyError(f"Unknown ablation {ablation_id!r}") from exc


async def run_ablation(
    ablation_id: str,
    scenario: ScenarioSpec,
    *,
    seed: int = 42,
) -> ScenarioRunResult:
    """Run a named mechanism ablation through an explicit paired variant."""
    config = ablation_config(ablation_id)
    if ablation_id == "A1" or ablation_id == "A2":
        result = await run_e2(scenario, seed=seed)
    elif ablation_id in ("A3", "A8", "A9"):
        result = await run_e3(scenario, seed=seed)
    elif ablation_id == "A4":
        result = await run_e2(scenario, seed=seed)
    elif ablation_id == "A5":
        result = await run_e3_with_recovery(
            scenario,
            seed=seed,
            recovery=RecoveryPolicy(
                retry_on_timeout=False,
                retry_on_retryable_failure=False,
                retry_on_agent_exception=False,
                retry_on_malformed=False,
            ),
        )
    elif ablation_id == "A6":
        result = await run_e0(scenario, seed=seed)
    elif ablation_id == "A7":
        result = await run_e3(scenario, seed=seed)
    else:
        result = await run_e3(scenario, seed=seed)

    mechanisms = ", ".join(
        f"{name}={str(active).lower()}"
        for name, active in config.mechanisms.items()
    )
    return result.model_copy(
        update={
            "config_id": ablation_id,
            "notes": result.notes
            + (
                (
                    f"Ablation mechanism contract: {mechanisms}. "
                    "Experimental sandbox only."
                ),
            ),
        }
    )


async def run_ablation_sweep(
    ablation_ids: Sequence[str],
    scenarios: Sequence[ScenarioSpec],
    *,
    seed: int = 42,
) -> tuple[ScenarioRunResult, ...]:
    results: list[ScenarioRunResult] = []
    for ablation_id in ablation_ids:
        for scenario in scenarios:
            results.append(await run_ablation(ablation_id, scenario, seed=seed))
    return tuple(results)


__all__ = [
    "ABLATION_CONFIGS",
    "ablation_config",
    "run_ablation",
    "run_ablation_sweep",
]
