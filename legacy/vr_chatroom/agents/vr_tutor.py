"""
XR Tutor Agent — renders RAR interventions as avatar utterances.
"""
from typing import Any, Dict

from .base_agent import RAIOSAgent


class XRTutor(RAIOSAgent):
    agent_id = "vr_tutor"

    def __init__(self, kernel):
        super().__init__(kernel)

    def run(self, intervention: Dict[str, str] = None, **kwargs) -> Dict[str, Any]:
        """RAIOS lifecycle entry point — delegates to avatar rendering."""
        if intervention is None:
            intervention = {}
        return self.render(intervention)

    def render(self, intervention: Dict[str, str]) -> Dict[str, str]:
        avatar_msg = {
            "text": intervention.get("text", ""),
            "reason": intervention.get("reason", ""),
            "summary": intervention.get("summary", ""),
            "role_instruction": intervention.get("role_instruction", ""),
            "next_task": intervention.get("next_task", ""),
        }
        self.kernel.append_decision({
            "author": self.agent_id,
            "category": "Tutor",
            "decision": avatar_msg["text"],
            "rationale": "Rendering RAR intervention as avatar utterance",
            "confidence": 85,
            "validation_status": "Validated",
        })
        return avatar_msg
