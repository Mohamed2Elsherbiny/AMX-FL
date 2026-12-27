"""Deterministic P5 sweep aggregation and manifest helpers."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from amxfl.experiments.models import ReproducibilityManifest, ScenarioRunResult
from amxfl.observability.tracing import canonical_hash


def aggregate_results(results: tuple[ScenarioRunResult, ...] | list[ScenarioRunResult]) -> dict[str, Any]:
    rows: dict[str, dict[str, Any]] = {}
    for result in results:
        config = rows.setdefault(
            result.config_id,
            {"runs": 0, "completed": 0, "held": 0, "failed": 0, "cancelled": 0,
             "invariant_violations": 0, "replay_matches": 0, "replay_attempted": 0},
        )
        config["runs"] += 1
        config[result.status] = int(config[result.status]) + 1
        config["invariant_violations"] += result.metrics.invariant_violations
        if result.metrics.replay_attempted:
            config["replay_attempted"] += 1
            if result.metrics.replay_match:
                config["replay_matches"] += 1
    return {"configs": rows, "total_runs": len(results)}


def write_p5_results(
    output_root: Path,
    *,
    results: tuple[ScenarioRunResult, ...] | list[ScenarioRunResult],
    manifest: ReproducibilityManifest,
) -> dict[str, Any]:
    output_root.mkdir(parents=True, exist_ok=True)
    payload = [result.model_dump(mode="json") for result in results]
    raw_path = output_root / "raw_runs.json"
    summary_path = output_root / "summary.json"
    manifest_path = output_root / "MANIFEST.json"
    raw_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = aggregate_results(results)
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest_payload = manifest.model_dump(mode="json")
    manifest_payload["artifact_hashes"] = {
        "raw_runs.json": canonical_hash(payload),
        "summary.json": canonical_hash(summary),
    }
    manifest_path.write_text(
        json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


__all__ = ["aggregate_results", "write_p5_results"]
