"""Versioned prompt builders for the M3 specialized agents."""
from __future__ import annotations

import json
from typing import Any

from amxfl.agents.evaluator import PedagogicalEvaluation
from amxfl.agents.equity import EquityReport
from amxfl.core.context import AgentContext
from amxfl.core.contracts import AgentRequest, GeneratedResponse
from amxfl.policies.interventions import InterventionDefinition
from amxfl.policies.models import SituationAssessment

MODERATOR_PROMPT_VERSION = "1.0.0"
TUTOR_PROMPT_VERSION = "1.0.0"
EVALUATOR_PROMPT_VERSION = "1.0.0"

INTERVENTION_IDS = (
    "rar.reflective_questioning",
    "rar.conceptual_hint",
    "rar.guided_explanation",
    "rar.misconception_correction",
    "rar.evidence_request",
    "rar.peer_engagement",
    "rar.conflict_mediation",
    "rar.consolidation",
)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _learner_summary(context: AgentContext) -> dict[str, Any]:
    summaries: dict[str, Any] = {}
    for learner_id, learner in sorted(context.learners.items()):
        summaries[learner_id] = learner.model_dump(mode="json")
    return summaries


def _evidence_summary(context: AgentContext) -> list[dict[str, Any]]:
    return [
        {
            "evidence_id": item.evidence_id,
            "content": item.content,
            "source_id": item.source_id,
            "source_type": item.source_type,
            "relevance_score": item.relevance_score,
            "metadata": item.metadata,
        }
        for item in context.evidence
    ]


def build_moderator_messages(
    request: AgentRequest, context: AgentContext
) -> tuple[str, str]:
    """Build system/user prompts for SituationAssessment generation."""
    recent_turns = [
        {
            "speaker_id": turn.speaker_id,
            "role": turn.role,
            "text": turn.text,
            "at": turn.at.isoformat(),
        }
        for turn in context.session.interaction_history[-8:]
    ]
    payload = {
        "prompt_version": MODERATOR_PROMPT_VERSION,
        "learner_id": request.payload.get("learner_id"),
        "learner_message": request.payload.get("message"),
        "repair_feedback": request.payload.get("repair_feedback"),
        "session": {
            "environment": context.session.environment,
            "learning_objective": context.session.learning_objective,
            "activity": context.session.activity,
            "current_question": context.session.current_question,
            "participant_ids": list(context.session.participant_ids),
            "recent_turns": recent_turns,
        },
        "learners": _learner_summary(context),
        "group": context.group.model_dump(mode="json") if context.group else None,
        "equity_report": context.metadata.get("equity_report"),
        "evidence": _evidence_summary(context),
        "constraints": context.metadata.get("constraints", {}),
    }
    system_prompt = (
        "You are the RAR moderator. Assess the pedagogical situation and return "
        "ONLY a JSON object matching the SituationAssessment schema. You may "
        "recommend an intervention, but a deterministic policy engine makes the "
        "final control decision. Prefer reflective or peer-engagement interventions "
        "when learners ask for a direct answer or when participation is inequitable. "
        "Provide misconception_target when recommending rar.misconception_correction. "
        f"Allowed intervention ids: {', '.join(INTERVENTION_IDS)}."
    )
    user_prompt = (
        "Assess this situation and return JSON only.\n"
        f"SituationAssessment schema: {_json(SituationAssessment.model_json_schema())}\n"
        f"Context: {_json(payload)}"
    )
    return system_prompt, user_prompt


def build_tutor_messages(
    request: AgentRequest,
    context: AgentContext,
    *,
    intervention: InterventionDefinition | None = None,
    assessment: SituationAssessment | None = None,
) -> tuple[str, str]:
    """Build system/user prompts for intervention-aligned response generation."""
    raw_intervention = (
        intervention.model_dump(mode="json")
        if intervention is not None
        else request.payload.get("intervention")
    )
    raw_assessment = (
        assessment.model_dump(mode="json")
        if assessment is not None
        else request.payload.get("assessment")
    )
    payload = {
        "prompt_version": TUTOR_PROMPT_VERSION,
        "learner_id": request.payload.get("learner_id"),
        "learner_message": request.payload.get("message"),
        "repair_feedback": request.payload.get("repair_feedback"),
        "intervention": raw_intervention,
        "assessment": raw_assessment,
        "constraints": request.payload.get("constraints", {}),
        "learners": _learner_summary(context),
        "group": context.group.model_dump(mode="json") if context.group else None,
        "equity_report": context.metadata.get("equity_report"),
        "evidence": _evidence_summary(context),
    }
    system_prompt = (
        "You are the Learning Tutor in a policy-governed pedagogical framework. "
        "Generate a response aligned with the selected intervention, its purpose, "
        "intended outcome, validation criteria, and constraints. Never reveal a "
        "final answer when the policy forbids answer leakage. Cite supplied "
        "evidence using [evidence_id] when using it. Return ONLY a JSON object "
        'of the form {"response_text": "...", "metadata": {...}}.'
    )
    user_prompt = (
        "Generate the intervention response and return JSON only.\n"
        f"GeneratedResponse schema: {_json(GeneratedResponse.model_json_schema())}\n"
        f"Context: {_json(payload)}"
    )
    return system_prompt, user_prompt


def build_evaluator_messages(
    request: AgentRequest, context: AgentContext
) -> tuple[str, str]:
    """Build prompts for advisory pedagogical evaluation of a validated response."""
    payload = {
        "prompt_version": EVALUATOR_PROMPT_VERSION,
        "intervention": request.payload.get("intervention"),
        "assessment": request.payload.get("assessment"),
        "draft_text": request.payload.get("draft_text"),
        "validation": request.payload.get("validation"),
        "equity_report": context.metadata.get("equity_report"),
        "evidence": _evidence_summary(context),
    }
    system_prompt = (
        "You are the Pedagogical Evaluator. Evaluate the response against the "
        "intended intervention, assistance appropriateness, answer safety, and "
        "evidence fidelity. You provide an advisory evaluation; deterministic "
        "validation remains authoritative. Return ONLY a JSON object matching "
        "PedagogicalEvaluation."
    )
    user_prompt = (
        "Evaluate this intervention response and return JSON only.\n"
        f"PedagogicalEvaluation schema: {_json(PedagogicalEvaluation.model_json_schema())}\n"
        f"Context: {_json(payload)}"
    )
    return system_prompt, user_prompt


def build_equity_context_summary(report: EquityReport) -> dict[str, Any]:
    """Small helper used by tests/tools that need a serializable equity summary."""
    return report.model_dump(mode="json")
