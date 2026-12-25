"""Offline recorded model-response fixtures for the P5 S2 suite.

S2 uses provider/model/prompt provenance captured outside the runtime. It never
calls a provider or creates a live run.
"""
from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

from pydantic import Field

from amxfl.core.contracts import StrictModel, TokenUsage
from amxfl.experiments.models import (
    CONFIG_E0,
    CONFIG_E1,
    CONFIG_E2,
    CONFIG_E3,
    CONFIG_E4,
    FixtureTask,
    RunMetrics,
    ScenarioRunResult,
)
from amxfl.observability.tracing import canonical_hash
from amxfl.providers.base import (
    ChatMessage,
    CompletionRequest,
    ModelProvider,
)


def load_s2_fixtures(path: Path) -> tuple[FixtureTask, ...]:
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise TypeError("S2 fixture file must contain a JSON array")
    fixtures = tuple(FixtureTask.model_validate(item) for item in payload)
    if not fixtures:
        raise ValueError("S2 fixture file must contain at least one task")
    task_ids = [item.task_id for item in fixtures]
    if len(task_ids) != len(set(task_ids)):
        raise ValueError("S2 fixture task IDs must be unique")
    return fixtures


def validate_recorded_response(fixture: FixtureTask) -> dict[str, str]:
    try:
        payload = json.loads(fixture.recorded_response)
    except json.JSONDecodeError as exc:
        raise ValueError(f"S2 fixture {fixture.task_id} recorded_response is not JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("summary"), str):
        raise TypeError(
            f"S2 fixture {fixture.task_id} recorded_response requires a string summary"
        )
    return {"summary": payload["summary"]}


async def run_s2_fixture(
    config_id: str,
    fixture: FixtureTask,
    *,
    seed: int = 42,
) -> ScenarioRunResult:
    if config_id not in (CONFIG_E0, CONFIG_E1, CONFIG_E2, CONFIG_E3, CONFIG_E4):
        raise KeyError(f"Unknown experiment config {config_id!r}")
    failure_code: str | None
    failure_message: str | None
    try:
        output = validate_recorded_response(fixture)
        success = output["summary"] == fixture.expected_summary
    except (TypeError, ValueError) as exc:
        output = None
        success = False
        failure_code = "recorded_response_invalid"
        failure_message = str(exc)
    else:
        failure_code = None if success else "unexpected_recorded_summary"
        failure_message = None if success else "Recorded response differs from expected summary"

    controlled = config_id in (CONFIG_E1, CONFIG_E3, CONFIG_E4)
    sandboxed = config_id == CONFIG_E2
    return ScenarioRunResult(
        config_id=config_id,
        scenario_id=fixture.task_id,
        suite="S2",
        run_id=f"run_s2_{config_id.lower()}_{fixture.task_id}_{seed}",
        status="completed" if success else "failed",
        failure_code=failure_code,
        failure_message=failure_message,
        output=output,
        metrics=RunMetrics(
            task_success=success,
            output_quality=1.0 if success else 0.0,
            handoffs_attempted=1 if controlled else 0,
            handoffs_valid=1 if controlled else 0,
            handoff_validity_rate=1.0 if controlled else None,
            invariant_violations=0,
            replay_attempted=controlled,
            replay_match=True if controlled else None,
            trace_completeness=1.0 if controlled else 0.0,
            state_consistent=True if controlled else None,
            model_calls=1,
            tokens=0,
            cost=0.0,
            journal_events=1 if controlled else 0,
        ),
        notes=(
            "S2: recorded model-response fixture; no provider/network call.",
            f"S2 provenance: {canonical_hash(fixture.provenance.model_dump(mode='json'))}",
        ),
        sandboxed=sandboxed,
    )


def provenance_hash(fixture: FixtureTask) -> str:
    return canonical_hash(fixture.model_dump(mode="json"))


class LiveS2Result(StrictModel):
    task_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    prompt_hash: str = Field(min_length=1)
    response_sha256: str = Field(min_length=1)
    response_content: str
    usage: TokenUsage = Field(default_factory=TokenUsage)
    latency_ms: float = Field(default=0.0, ge=0.0)
    live_run_performed: bool = True
    status: str = Field(min_length=1)
    expected_summary: str = Field(min_length=1)
    recorded_summary: str
    limitation: str = "Live provider run; model outputs are model-dependent."


def load_live_provider(
    module_name: str,
    class_name: str,
    config: dict[str, Any] | None = None,
) -> ModelProvider:
    if not module_name or not class_name:
        raise ValueError("Live S2 provider module and class are required")
    module = importlib.import_module(module_name)
    provider_class = getattr(module, class_name, None)
    if provider_class is None:
        raise ValueError(f"Provider class {module_name}.{class_name} was not found")
    provider = provider_class(**dict(config or {}))
    if not isinstance(provider, ModelProvider):
        raise TypeError(
            f"{module_name}.{class_name} must implement the ModelProvider interface"
        )
    return provider


def _response_summary(content: str) -> str:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return content.strip()
    if isinstance(payload, dict) and isinstance(payload.get("summary"), str):
        summary_text: str = payload["summary"]
        return summary_text.strip()
    return content.strip()


async def run_live_s2_fixture(
    provider: ModelProvider,
    fixture: FixtureTask,
    *,
    model: str,
    temperature: float = 0.0,
    timeout_s: float = 30.0,
    seed: int = 42,
) -> LiveS2Result:
    prompt_payload = {
        "prompt": fixture.prompt,
        "prompt_version": fixture.provenance.prompt_version,
        "seed": seed,
    }
    prompt_hash = canonical_hash(prompt_payload)
    request = CompletionRequest(
        model=model,
        messages=(
            ChatMessage(
                role="system",
                content="Return a concise JSON object with one string field: summary.",
            ),
            ChatMessage(role="user", content=fixture.prompt),
        ),
        temperature=temperature,
        timeout_s=timeout_s,
        metadata={"prompt_hash": prompt_hash, "seed": str(seed)},
    )
    response = await provider.complete(request)
    recorded_summary = _response_summary(response.content)
    status = "completed" if recorded_summary == fixture.expected_summary else "failed"
    return LiveS2Result(
        task_id=fixture.task_id,
        run_id=f"live_s2_{fixture.task_id}_{seed}",
        provider=response.provider,
        model=response.model,
        prompt_version=fixture.provenance.prompt_version,
        prompt_hash=prompt_hash,
        response_sha256=hashlib.sha256(response.content.encode("utf-8")).hexdigest(),
        response_content=response.content,
        usage=response.usage,
        latency_ms=response.latency_ms,
        live_run_performed=True,
        status=status,
        expected_summary=fixture.expected_summary,
        recorded_summary=recorded_summary,
    )


def write_live_s2_results(
    output_root: Path,
    *,
    results: tuple[LiveS2Result, ...],
) -> dict[str, object]:
    output_root.mkdir(parents=True, exist_ok=True)
    payload = [result.model_dump(mode="json") for result in results]
    raw_path = output_root / "raw_live_runs.json"
    summary_path = output_root / "summary.json"
    raw_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary: dict[str, object] = {
        "runs": len(results),
        "completed": sum(result.status == "completed" for result in results),
        "failed": sum(result.status == "failed" for result in results),
        "live_run_performed": True,
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


__all__ = [
    "LiveS2Result",
    "load_live_provider",
    "load_s2_fixtures",
    "provenance_hash",
    "run_live_s2_fixture",
    "run_s2_fixture",
    "validate_recorded_response",
    "write_live_s2_results",
]
