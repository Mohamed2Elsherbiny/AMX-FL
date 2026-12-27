"""Shared test helpers: scripted deterministic agents without network access."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel

from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.agents.equity import EquityReport
from amxfl.agents.evaluator import PedagogicalEvaluation
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentError,
    AgentRequest,
    AgentResponse,
    GeneratedResponse,
)
from amxfl.policies.models import SituationAssessment

ScriptItem = Any


def make_assessment(
    *,
    recommended: str | None = "rar.reflective_questioning",
    required: bool = True,
    misconception_target: str | None = None,
) -> SituationAssessment:
    return SituationAssessment(
        intervention_required=required,
        situation="direct_answer_request" if required else "on_task_progress",
        recommended_intervention_id=recommended,
        policy_reference="RAR-TEST",
        confidence=0.9,
        reasoning_summary="Scripted assessment for deterministic tests.",
        target_learner_id="student_01",
        misconception_target=misconception_target,
    )


class _ScriptedAgent(BaseAgent):
    def __init__(
        self,
        *,
        config: AgentConfig | None = None,
        script: Sequence[ScriptItem] = (),
        default: ScriptItem | None = None,
    ) -> None:
        super().__init__(
            config or AgentConfig(agent_id=self.agent_id, version=self.version),
            None,
        )
        self.script: list[ScriptItem] = list(script)
        self.default = default
        self.calls: list[tuple[AgentRequest, AgentContext]] = []

    def _next_item(self, request: AgentRequest, context: AgentContext) -> ScriptItem:
        if self.script:
            item = self.script.pop(0)
        elif self.default is not None:
            item = self.default
        else:
            raise AssertionError(f"{self.agent_id} received an unexpected call")
        if callable(item):
            return item(request, context)
        return item

    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        self.calls.append((request, context))
        item = self._next_item(request, context)
        if item == "__sleep__":
            await asyncio.sleep(1.0)
            item = {"unreachable": True}
        if isinstance(item, AgentError):
            return self.make_error_response(request, item)
        if isinstance(item, BaseModel):
            item = item.model_dump(mode="json")
        if isinstance(item, AgentResponse):
            return item
        if not isinstance(item, dict):
            raise TypeError(f"Unsupported script item: {type(item).__name__}")
        return AgentResponse(
            request_id=request.request_id,
            agent_id=self.agent_id,
            agent_version=self.version,
            status="ok",
            output=item,
            latency_ms=0.05,
            trace_id=request.trace_id,
        )


class ScriptedModerator(_ScriptedAgent):
    agent_id = "test-moderator"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("moderator",),
        input_models=("AgentRequest",),
        output_models=("SituationAssessment",),
        requires_provider=False,
    )
    output_model = SituationAssessment


class ScriptedTutor(_ScriptedAgent):
    agent_id = "test-tutor"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("tutor",),
        input_models=("AgentRequest",),
        output_models=("GeneratedResponse",),
        requires_provider=False,
    )
    output_model = GeneratedResponse


class ScriptedEquityMonitor(_ScriptedAgent):
    agent_id = "test-equity-monitor"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("equity_monitor",),
        input_models=("AgentRequest",),
        output_models=("EquityReport",),
        requires_provider=False,
    )
    output_model = EquityReport


class ScriptedEvaluator(_ScriptedAgent):
    agent_id = "test-evaluator"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("pedagogical_evaluator",),
        input_models=("AgentRequest",),
        output_models=("PedagogicalEvaluation",),
        requires_provider=False,
    )
    output_model = PedagogicalEvaluation


def make_evaluation(
    *,
    intervention_id: str = "rar.reflective_questioning",
    compliant: bool = True,
    flags: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "intervention_id": intervention_id,
        "intervention_alignment": 0.92,
        "assistance_appropriateness": 0.9,
        "answer_safety": 1.0,
        "compliant": compliant,
        "flags": list(flags),
        "rationale": "Advisory scripted evaluation.",
    }


def make_agents(
    *,
    moderator_script: Sequence[ScriptItem] = (),
    tutor_script: Sequence[ScriptItem] = (),
    moderator_default: ScriptItem | None = None,
    tutor_default: ScriptItem | None = None,
    moderator_config: AgentConfig | None = None,
    tutor_config: AgentConfig | None = None,
) -> tuple[ScriptedModerator, ScriptedTutor]:
    return (
        ScriptedModerator(
            config=moderator_config,
            script=moderator_script,
            default=moderator_default,
        ),
        ScriptedTutor(
            config=tutor_config,
            script=tutor_script,
            default=tutor_default,
        ),
    )
